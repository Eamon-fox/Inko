import AVFoundation
import Cocoa
import ServiceManagement
import SwiftUI

final class Desk: NSObject, NSApplicationDelegate, ObservableObject, NSWindowDelegate {
  let development = AppProfile.current == .development
  @Published var hotkeyPaused = false
  @Published var useInstalledKey = AppProfile.current == .development
    && UserDefaults.standard.bool(forKey: "useInstalledKey")
  @Published var words = [String]()
  @Published var history = [Entry]()
  @Published var phase = Phase.idle
  @Published var message = "正在准备"
  @Published var hasKey = false
  @Published var access = false
  @Published var micOK = false
  @Published var page = 0
  @Published var last = ""
  @Published var pending = [String]()
  @Published var rank = Ranking([], [], [:], [])
  var lastRank = Date.distantPast
  var priorityOK = true
  let watcher = EditWatch()
  let prompt = WordPrompt()
  var recent: [RecentContext] = []
  var contextID = UUID()
  @Published var keyName = UserDefaults.standard.bool(forKey: "rightOption") ? "右 Option" : "Fn"
  @Published var modelID = SpeechModel.saved()
  @Published var recordingLimit = RecordingLimit.saved() {
    didSet { UserDefaults.standard.set(recordingLimit.rawValue, forKey: RecordingLimit.key) }
  }
  @Published var login = SMAppService.mainApp.status == .enabled
  var overlay = Overlay()
  var keys = Keys()
  var item: NSStatusItem!
  var window: NSWindow!
  var mic: Mic?
  var stream: Stream?
  var target: Focus?
  var trial = false
  var changed = false
  var historyOK = true
  var dictOK = true
  var started = 0.0
  var stopped = 0.0
  var lastToggle = 0.0
  var observer: NSObjectProtocol?
  var timer: Timer?
  var current: Double { ProcessInfo.processInfo.systemUptime }
  var active: Bool { phase == .listening || phase == .busy }
  var trialReady: Bool { micOK && hasKey }
  var ready: Bool { trialReady && access && !hotkeyPaused }
  var trialOnly: Bool { development && (hotkeyPaused || !access) }
  func applicationDidFinishLaunching(_ notification: Notification) {
    item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    item.button?.target = self
    item.button?.action = #selector(clicked)
    item.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
    updateIcon()
    do { words = try Local.words() } catch { dictOK = false }
    refreshData()
    window = NSWindow(
      contentRect: NSRect(x: 0, y: 0, width: 784, height: 522),
      styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
      backing: .buffered, defer: false)
    window.title = AppProfile.current.title
    window.titleVisibility = .hidden
    window.titlebarAppearsTransparent = true
    window.isReleasedWhenClosed = false
    window.contentView = NSHostingView(rootView: Home(d: self))
    window.minSize = NSSize(width: 730, height: 490)
    window.center()
    keys.onToggle = { [weak self] in
      guard let self, !self.shouldPauseHotkey else { return }
      self.toggle(false)
    }
    keys.cancel = { [weak self] in self?.cancel() }
    keys.onInput = { [weak self] in
      if self?.phase == .busy { self?.changed = true }
    }
    observer = NSWorkspace.shared.notificationCenter.addObserver(
      forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main
    ) { [weak self] n in
      guard let d = self, d.phase == .busy, !d.trial,
        let app = n.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
      else { return }
      if app.processIdentifier != d.target?.pid { d.changed = true }
    }
    check()
    message = readinessMessage
    if !dictOK { message = "无法读取词典，原文件已保护" }
    if !historyOK { message = "历史记录暂时无法解密" }
    if !ready { page = 3 }
    timer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in
      self?.check()
      self?.refreshRankingIfIdle()
    }
    if development || !ready || CommandLine.arguments.contains("--show") { openWindow() }
  }
  var readinessMessage: String {
    if ready { return "已就绪" }
    if development && trialReady { return "可在「口述」页试写" }
    return "请在设置中完成授权和密钥配置"
  }
  func selectInstalledKey(_ enabled: Bool) {
    guard development, !active else { return }
    useInstalledKey = enabled
    UserDefaults.standard.set(enabled, forKey: "useInstalledKey")
    hasKey = (try? Vault.key(useInstalled: enabled)) != nil
    message = enabled && !hasKey ? "无法读取正式版密钥，请检查钥匙串授权或单独填写" : readinessMessage
  }
  func refreshData() {
    hasKey = (try? Vault.key(useInstalled: useInstalledKey)) != nil
    do {
      history = try Local.entries()
      historyOK = true
    } catch { historyOK = false }
    do {
      let priorities = try Local.priorities()
      rank = Ranking(words, history, priorities, Local.preferred)
      priorityOK = true
      lastRank = Date()
    } catch {
      priorityOK = false
      rebuild()
    }
  }
  func clearContext() {
    contextID = UUID()
    recent.removeAll()
  }
  func rebuild() {
    rank = Ranking(words, history, rank.edits, Local.preferred)
    lastRank = Date()
    clearContext()
  }
  private var refreshingRank = false
  // Reindexing up to 2,500 records must not delay microphone startup.
  func refreshRankingIfIdle() {
    guard !active, !refreshingRank, Date().timeIntervalSince(lastRank) > 300 else { return }
    refreshingRank = true
    let stamp = lastRank, entries = history, names = words, edits = rank.edits
    DispatchQueue.global(qos: .utility).async {
      let updated = Ranking(names, entries, edits, Local.preferred)
      DispatchQueue.main.async { [weak self] in
        guard let self else { return }
        self.refreshingRank = false
        // Discard if a newer write, edit, deletion or reload won the race.
        guard self.lastRank == stamp, self.history.first?.id == entries.first?.id,
          self.rank.edits == edits else { return }
        let excluded = self.rank.superseded
        self.rank = updated
        self.rank.superseded = excluded
        self.lastRank = Date()
      }
    }
  }
  func prepareHints() -> HintSnapshot {
    if UserDefaults.standard.bool(forKey: "noWords") { return HintSnapshot() }
    let now = Date()
    recent.removeAll { now.timeIntervalSince($0.time) >= 1800 }
    let prior = UserDefaults.standard.bool(forKey: "noContext") ? [] : recent
    return HintSnapshot(rank.select(context: prior, now: now))
  }
  // Collect dictionary matches only after successful delivery. Starting dictation
  // never looks at the frontmost app, window or insertion point.
  func rememberContext(_ focus: Focus) {
    guard !UserDefaults.standard.bool(forKey: "noWords"), !UserDefaults.standard.bool(forKey: "noContext") else { return }
    let lex = rank.lex
    contextID = UUID()
    let stamp = contextID
    DispatchQueue.global(qos: .utility).async {
      guard let (heading, body) = focus.context() else { return }
      let snapshot = RecentContext(lex, title: heading, body: body)
      DispatchQueue.main.async { [weak self] in
        guard let self, self.contextID == stamp, !UserDefaults.standard.bool(forKey: "noContext") else { return }
        self.recent = Array((self.recent + [snapshot]).suffix(2))
      }
    }
  }
  func boost(_ word: String) {
    guard priorityOK else { message = "无法读取本机纠正记录，已保留原文件"; return }
    rank.edits[word] = Date()
    rank.record(word, Date())
    do { try Local.storePriorities(rank.edits) }
    catch { message = "本次词条优先级未能保存" }
  }
  func consider(_ correction: (String, Set<String>)) {
    let (word, removed) = correction
    guard !UserDefaults.standard.bool(forKey:"noLearning") else { return }
    if let w = rank.lex.index[word.lowercased()] {
      rank.suppress(removed)
      boost(w)
      return
    }
    pending = Array(([word] + pending.filter { $0 != word }).prefix(8))
    prompt.show(word) { [weak self] keep in self?.decide(word, keep) }
  }
  func decide(_ word:String, _ keep:Bool) {
    prompt.hide()
    if keep {
      saveWords([word] + words.filter { $0.lowercased() != word.lowercased() })
      guard words.contains(word) else { return }
      boost(word)
    }
    pending.removeAll { $0 == word }
  }
  var shouldPauseHotkey: Bool {
    guard development else { return false }
    let installed = NSRunningApplication.runningApplications(withBundleIdentifier: AppProfile.installed.rawValue)
    return AppProfile.current.pausesHotkey(installedRunning: !installed.isEmpty)
  }
  func check() {
    let paused = shouldPauseHotkey
    let authorized = AXIsProcessTrusted()
    if (paused || !authorized) && keys.tap != nil { keys.uninstall() }
    if !paused && authorized && keys.tap == nil { keys.install() }
    let a = authorized && (paused || keys.tap != nil)
    let m = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
    if access != a || micOK != m || hotkeyPaused != paused {
      hotkeyPaused = paused
      access = a
      micOK = m
      if !active { message = readinessMessage }
      if paused && phase == .listening && !trial {
        trial = true
        page = 0
        message = "正式版已启动，本次仅试写。请点击「结束口述」。"
        openWindow()
      }
      updateIcon()
    }
  }
  func updateIcon() {
    let icon = NSImage(
      systemSymbolName: phase == .listening
        ? "record.circle.fill" : phase == .busy ? "ellipsis.circle" : development ? "hammer.circle" : "waveform.circle",
      accessibilityDescription: AppProfile.current.title)
    icon?.isTemplate = true
    item.button?.image = icon
    item.button?.toolTip = AppProfile.current.title + (hotkeyPaused ? " · 全局键已暂停" : " · " + keyName + " 口述")
  }
  @objc func clicked() {
    if NSApp.currentEvent?.type == .rightMouseUp {
      let m = NSMenu()
      for (s, a) in [
        ("打开 " + AppProfile.current.title, #selector(openWindow)), ("设置", #selector(settings)),
        ("退出 " + AppProfile.current.title, #selector(quit)),
      ] {
        let i = m.addItem(withTitle: s, action: a, keyEquivalent: "")
        i.target = self
      }
      item.menu = m
      item.button?.performClick(nil)
      item.menu = nil
    } else {
      openWindow()
    }
  }
  @objc func openWindow() {
    NSApp.activate(ignoringOtherApps: true)
    window.makeKeyAndOrderFront(nil)
  }
  @objc func settings() {
    page = 3
    openWindow()
  }
  @objc func quit() { NSApp.terminate(nil) }
  func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool
  {
    openWindow()
    return true
  }
  func applicationWillTerminate(_ notification: Notification) {
    stream?.cancel()
    mic?.stop()
  }
  func allowMic() {
    if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined {
      AVCaptureDevice.requestAccess(for: .audio) { _ in DispatchQueue.main.async { self.check() } }
    } else {
      privacy("Microphone")
    }
  }
  func privacy(_ name: String) {
    NSWorkspace.shared.open(
      URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_" + name)!)
  }
  func allowAccess() {
    let options = ["AXTrustedCheckOptionPrompt": true] as CFDictionary
    _ = AXIsProcessTrustedWithOptions(options)
    privacy("Accessibility")
  }
  func setLogin(_ enable: Bool) {
    do {
      if enable {
        try SMAppService.mainApp.register()
      } else {
        try SMAppService.mainApp.unregister()
      }
      login = SMAppService.mainApp.status == .enabled
      message = SMAppService.mainApp.status == .requiresApproval ? "请在系统登录项中允许 Inko" : "设置已保存"
    } catch { message = "请检查系统登录项" }
  }
  func saveWords(_ list: [String]) {
    guard dictOK else {
      message = "原词典读取失败，已暂停修改"
      return
    }
    do {
      try Local.write(JSONEncoder().encode(list), to: Local.dict)
      words = list
      rebuild()
      pending.removeAll { rank.lex.index[$0.lowercased()] != nil }
      if priorityOK { try Local.storePriorities(rank.edits) }
      message = "词典已保存在此 Mac"
    } catch { message = "无法保存词典" }
  }
  func saveHistory(_ list: [Entry]) {
    guard historyOK else {
      message = "原历史暂时无法读取，未覆盖"
      return
    }
    do {
      try Local.store(list)
      history = list
    } catch { message = "历史保存失败，请复制本次结果" }
  }
  func toggle(_ local: Bool) {
    if current - lastToggle < 0.18 { return }
    lastToggle = current
    if phase == .listening {
      stop()
      return
    }
    if phase == .busy { return }
    prompt.hide()
    if let term = watcher.finish() { consider(term) }
    check()
    guard local ? trialReady : ready else {
      settings()
      return
    }
    trial = local
    target = nil
    changed = false
    do {
      let net = Stream(key: try Vault.key(useInstalled: useInstalledKey),
                       recordingLimit: recordingLimit, modelID: modelID)
      let device = Mic()
      stream = net
      mic = device
      started = current
      phase = .listening
      keys.active = true
      updateIcon()
      message = trialOnly ? "正在听，点击「结束口述」停止录音" : "正在听，再按一次 " + keyName + " 结束"
      overlay.show(.listening)
      net.start(
        prepareHints(),
        !UserDefaults.standard.bool(forKey: "noPolish")
      ) { [weak self, weak net] result in
        guard let self, let net, self.stream === net else { return }
        self.receive(result)
      }
      try device.start { [weak self, weak net] data, level in
        net?.push(data)
        DispatchQueue.main.async {
          guard let self, let net, self.stream === net, self.phase == .listening else { return }
          self.overlay.show(.listening, level: level)
        }
      }
      let deadline = DispatchTime.now() + .seconds(net.recordingLimit.rawValue)
      DispatchQueue.main.asyncAfter(deadline: deadline) { [weak self, weak net] in
        if let self, let net, self.stream === net, self.phase == .listening { self.stop() }
      }
    } catch { fail(error) }
  }
  func stop() {
    stopped = current
    phase = .busy
    changed = false
    target = trial ? nil : Focus.capture()
    updateIcon()
    overlay.show(.busy)
    message = "千问识别中"
    mic?.stop()
    mic = nil
    stream?.finish()
  }
  func reset() {
    mic?.stop()
    mic = nil
    stream?.cancel()
    stream = nil
    target = nil
    phase = .idle
    keys.active = false
    updateIcon()
  }
  func cancel() {
    guard active, keys.active else { return }
    reset()
    overlay.show(.canceled)
    message = "已取消"
  }
  func fail(_ e: Error) {
    reset()
    message = (e as? Issue)?.reason ?? "识别未完成，请检查网络或麦克风"
    overlay.show(.notice, message)
  }
  func receive(_ result: Result<String, Error>) {
    switch result {
    case .failure(let e): fail(e)
    case .success(let text):
      let secs = max(0.1, stopped - started)
      let tooLong = Double(text.filter { $0.isLetter || $0.isNumber }.count) > max(32, secs * 12)
      let tokens = text.lowercased().split { !$0.isASCII || !$0.isLetter }.filter { $0.count >= 2 }
      let repeatCount = Dictionary(grouping: tokens, by: { $0 }).values.map(\.count).max() ?? 0
      let blocked = tooLong || Double(repeatCount) >= max(8, secs * 0.8)
      guard !blocked, !trial, let session = stream else {
        record(text, blocked ? .blocked : .trial)
        return
      }
      keys.active = false
      Delivery.deliver(text, to: changed ? nil : target) { [weak self] outcome in
        guard let self, self.stream === session else { return }
        self.record(text, outcome)
      }
    }
  }
  func record(_ text: String, _ outcome: Delivery) {
    let delay = current - stopped
    let note = outcome.note
    let entry = Entry(text:text, delay:delay, note:note, termCount:stream?.termCount, inputTokens:stream?.inputTokens)
    if outcome == .written, let focus = target {
      rank.observe(text, Date())
      rememberContext(focus)
      if !UserDefaults.standard.bool(forKey:"noLearning") {
        watcher.start(focus, text:text, lex:rank.lex) { [weak self] in self?.consider($0) }
      }
    }
    last = text
    reset()
    message = note + String(format: "  ·  %.2f 秒", delay)
    saveHistory([entry] + history)
    if outcome == .failed {
      overlay.show(.notice, note, copyAction: { [weak self] in
        NSPasteboard.general.clearContents()
        let copied = NSPasteboard.general.setString(text, forType: .string)
        self?.overlay.show(.notice, copied ? "已复制，按 ⌘V 粘贴" : "复制失败，请查看历史")
      })
    } else if outcome == .written || outcome == .trial {
      overlay.show(.success)
    } else {
      overlay.show(.notice, note)
    }
  }
}

struct Home: View {
  @ObservedObject var d: Desk
  @State var secret = ""
  @State private var modelDraft = SpeechModel.saved()
  @State var word = ""
  @State var search = ""
  @AppStorage("noWords") var noWords = false
  @AppStorage("noPolish") var noPolish = false
  @AppStorage("noContext") var noContext = false
  @AppStorage("noLearning") var noLearning = false
  let accent = Color(red: 0.86, green: 0.31, blue: 0.19)
  let pages = ["口述", "历史记录", "个人词典", "设置"]
  let icons = [
    "waveform", "clock.arrow.circlepath", "character.book.closed", "slider.horizontal.3",
  ]
  func copy(_ t: String) {
    NSPasteboard.general.clearContents()
    NSPasteboard.general.setString(t, forType: .string)
    d.message = "已复制"
  }
  var body: some View {
    HStack(spacing: 0) {
      VStack(alignment: .leading, spacing: 8) {
        HStack(spacing: 9) {
          Image(systemName: "waveform").font(.system(size: 18, weight: .bold)).foregroundStyle(
            .white
          ).frame(width: 34, height: 34).background(accent, in: RoundedRectangle(cornerRadius: 11))
          Text(AppProfile.current.title).font(.system(size: d.development ? 16 : 20, weight: .semibold))
        }.padding(.bottom, 22)
        ForEach(0..<4, id: \.self) { i in
          Button {
            d.page = i
            search = ""
          } label: {
            HStack {
              Image(systemName: icons[i]).frame(width: 21)
              Text(pages[i])
              Spacer()
            }
            .padding(11).background(
              d.page == i ? Color.primary.opacity(0.085) : .clear,
              in: RoundedRectangle(cornerRadius: 10)
            )
            .contentShape(Rectangle())
          }.buttonStyle(.plain)
        }
        Spacer()
        Label(d.ready ? "千问已就绪" : d.trialReady ? "可在应用内试写" : "等待配置",
              systemImage: "circle.fill").font(.caption)
          .foregroundStyle(d.ready ? Color.green : accent)
        Button("退出 " + AppProfile.current.title, action: d.quit).buttonStyle(.plain).foregroundStyle(.secondary).padding(
          .top, 8)
      }.padding(18).padding(.top, 25).frame(width: 168).background(.thinMaterial)
      Divider()
      VStack(alignment: .leading, spacing: 16) {
        HStack {
          Text(pages[d.page]).font(.system(size: 23, weight: .semibold))
          Spacer()
          Text(d.modelID == SpeechModel.defaultID ? "千问 3.1 Message" : d.modelID)
            .font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            .help(d.modelID)
        }
        if d.hotkeyPaused {
          Text("正式版正在运行。开发版可在「口述」页试写，退出正式版后可用全局口述键。")
            .font(.callout).foregroundStyle(accent).fixedSize(horizontal: false, vertical: true)
        }
        switch d.page {
        case 0: dictation
        case 1: records
        case 2: dictionary
        default: config
        }
        Spacer(minLength: 0)
        Text(d.message).font(.callout).foregroundStyle(.secondary).lineLimit(2)
      }.padding(28).padding(.top, 12).frame(
        maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }.frame(minWidth: 730, minHeight: 490).tint(accent)
  }
  var dictation: some View {
    VStack(alignment: .leading, spacing: 16) {
      VStack(alignment: .leading, spacing: 12) {
        Text(
          d.phase == .listening ? "正在听…" : d.phase == .busy ? "识别中…" :
            d.trialOnly ? "在 Inko 里试写" : "按一下 " + d.keyName + "，开始口述"
        ).font(.title2.bold())
        Text(d.trialOnly ? "点击下方按钮开始和结束录音。语音发送至百炼，结果保留在开发版。" :
          "说完后点好输入框，再按一次粘贴。没有光标时自动复制。Esc 取消。").foregroundStyle(.secondary)
        HStack {
          Button(d.phase == .listening ? "结束口述" : "在这里试写") { d.toggle(true) }.buttonStyle(
            .borderedProminent
          ).disabled(d.phase == .busy)
          if d.active { Button("取消") { d.cancel() } }
        }
      }.frame(maxWidth: .infinity, alignment: .leading).padding(22).background(
        accent.opacity(0.09), in: RoundedRectangle(cornerRadius: 16))
      HStack {
        Text("最近一次").font(.headline)
        Spacer()
        Button("复制") { copy(d.last.isEmpty ? d.history.first?.text ?? "" : d.last) }.disabled(
          d.last.isEmpty && d.history.isEmpty)
      }
      ScrollView {
        Text(d.last.isEmpty ? d.history.first?.text ?? "还没有口述记录" : d.last).textSelection(.enabled)
          .frame(maxWidth: .infinity, alignment: .leading).padding(16)
      }
      .frame(maxWidth: .infinity, maxHeight: .infinity).background(
        Color.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 12))
    }
  }
  var records: some View {
    VStack {
      TextField("搜索本机历史", text: $search).textFieldStyle(.roundedBorder)
      List(d.history.filter { search.isEmpty || $0.text.localizedCaseInsensitiveContains(search) })
      { entry in
        VStack(alignment: .leading, spacing: 8) {
          HStack {
            Text(entry.date, format: .dateTime.month().day().hour().minute())
            Text(entry.note + String(format: " · %.2f 秒", entry.delay))
            Spacer()
            Button("复制") { copy(entry.text) }
            Button("删除") {
              if d.history.first?.id == entry.id { d.last = "" }
              d.saveHistory(d.history.filter { $0.id != entry.id })
              d.rebuild()
            }
          }.font(.caption).foregroundStyle(.secondary).buttonStyle(.borderless)
          if let n = entry.termCount {
            Text("热词 \(n) 条" + (entry.inputTokens.map { " · 输入 \($0) token" } ?? ""))
              .font(.caption).foregroundStyle(.secondary)
          }
          Text(entry.text).textSelection(.enabled)
        }.padding(.vertical, 7)
      }.listStyle(.plain)
    }
  }
  var dictionary: some View {
    VStack(alignment: .leading, spacing: 10) {
      Text(
        "本机 \(d.words.count) 条 · \(noWords ? "热词已关闭" : "每次动态选择，最多 30 条") · 只提示识别，不替换原文"
      ).font(.caption).foregroundStyle(.secondary)
      HStack {
        TextField("输入常用词的正确拼写", text: $word).textFieldStyle(.roundedBorder).onSubmit { add() }
        Button("添加") { add() }.buttonStyle(.borderedProminent)
      }
      TextField("查找词条", text: $search).textFieldStyle(.roundedBorder)
      List {
        ForEach(d.pending.filter { search.isEmpty || $0.localizedCaseInsensitiveContains(search) }, id: \.self) { w in
          HStack {
            Text(w)
            Spacer()
            Button("加入词典") { d.decide(w,true) }.buttonStyle(.borderless)
            Button("忽略") { d.decide(w,false) }.buttonStyle(.borderless).foregroundStyle(.secondary)
          }
        }
        ForEach(d.words.filter { search.isEmpty || $0.localizedCaseInsensitiveContains(search) }, id: \.self) { w in
        HStack {
          Text(w).textSelection(.enabled)
          if let t = d.rank.edits[w], Date().timeIntervalSince(t) < 7*86400 {
            Text("近期纠正 · 优先").font(.caption).foregroundStyle(accent)
          }
          Spacer()
          Button("移除") { d.saveWords(d.words.filter { $0 != w }) }.buttonStyle(.borderless)
            .foregroundStyle(.secondary)
        }}
      }.listStyle(.plain)
    }
  }
  func add() {
    let w = word.trimmingCharacters(in: .whitespacesAndNewlines)
    guard Lexicon.accepts(w) else {
      d.message = "请输入 2 到 32 个有效字符"
      return
    }
    d.saveWords([w] + d.words.filter { $0.lowercased() != w.lowercased() })
    if d.words.contains(w) { d.boost(w) }
    word = ""
  }
  private func saveModel() {
    do {
      d.modelID = try SpeechModel.save(modelDraft)
      modelDraft = d.modelID
      d.message = "模型 ID 已保存，下次口述生效"
    } catch { d.message = error.localizedDescription }
  }
  var config: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 13) {
        HStack {
          Text("全局口述键").font(.headline)
          Spacer()
          Picker(
            "",
            selection: Binding(
              get: { d.keyName },
              set: { name in
                UserDefaults.standard.set(name != "Fn", forKey: "rightOption")
                d.keyName = name
                d.updateIcon()
              })
          ) {
            Text("Fn").tag("Fn")
            Text("右 Option").tag("右 Option")
          }.labelsHidden().pickerStyle(.segmented).frame(width: 164).disabled(d.hotkeyPaused)
        }
        HStack {
          Text("单次口述时长上限").font(.headline)
          Spacer()
          Picker("单次口述时长上限", selection: $d.recordingLimit) {
            ForEach(RecordingLimit.allCases, id: \.self) { limit in
              Text("\(limit.rawValue / 60) 分钟").tag(limit)
            }
          }.labelsHidden().frame(width: 164).disabled(d.active)
        }
        HStack {
          Text("麦克风")
          Spacer()
          Button(d.micOK ? "已允许" : "允许麦克风") { d.allowMic() }.disabled(d.micOK)
        }
        HStack {
          Text("辅助功能 · 全局按键和光标输入")
          Spacer()
          Button(d.access ? "已允许" : "打开辅助功能") { d.allowAccess() }.disabled(d.access)
        }
        Divider()
        Text("百炼北京地域").font(.headline)
        if d.development {
          Toggle("使用正式版的百炼密钥（只读）", isOn: Binding(
            get: { d.useInstalledKey }, set: { secret = ""; d.selectInstalledKey($0) }
          )).disabled(d.active)
        }
        if d.useInstalledKey {
          Text(d.hasKey ? "已连接正式版钥匙串，听写按实际用量计费。" : "未读取到密钥。可关闭上方选项，单独填写开发版密钥。")
            .font(.caption).foregroundStyle(.secondary)
        } else {
          HStack {
            SecureField(d.hasKey ? "密钥已存入钥匙串，留空沿用" : "填写百炼 API Key", text: $secret).textFieldStyle(
              .roundedBorder)
            Button("保存密钥") {
              do {
                try Vault.save(secret.trimmingCharacters(in: .whitespacesAndNewlines))
                secret = ""
                d.refreshData()
                d.message = "密钥已保存"
              } catch { d.message = error.localizedDescription }
            }.disabled(secret.isEmpty)
          }
        }
        VStack(alignment: .leading, spacing: 5) {
          HStack {
            Text("模型 ID")
            TextField("输入模型 ID", text: $modelDraft)
              .textFieldStyle(.roundedBorder).autocorrectionDisabled().onSubmit(saveModel)
            Menu {
              Button("默认 · " + SpeechModel.defaultID) { modelDraft = SpeechModel.defaultID }
              if d.modelID != SpeechModel.defaultID {
                Button("当前 · " + d.modelID) { modelDraft = d.modelID }
              }
            } label: {
              Image(systemName: "chevron.down")
            }.menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
              .accessibilityLabel("选择模型 ID").help("选择默认或当前模型")
            Button("保存模型", action: saveModel).disabled(modelDraft == d.modelID)
          }
          Text("可直接输入兼容百炼 Message 语音识别接口的模型 ID。")
            .font(.caption).foregroundStyle(.secondary)
        }.disabled(d.active)
        Toggle("千问原生润色", isOn: Binding(get: { !noPolish }, set: { noPolish = !$0 }))
        Toggle("使用动态热词", isOn: Binding(get: { !noWords }, set: { noWords = !$0; d.clearContext() }))
        Toggle("参考最近写入的窗口", isOn: Binding(get: { !noContext }, set: { noContext = !$0; d.clearContext() })).disabled(noWords)
        Toggle("口述后检查输入框纠正", isOn: Binding(get: { !noLearning }, set: { enabled in
          noLearning = !enabled
          if !enabled { d.watcher.cancel(); d.prompt.hide(); d.pending.removeAll() }
        }))
        Text("成功写入后在本机匹配词典，供后续口述参考。新词经你确认才加入。").font(.caption).foregroundStyle(.secondary)
        if !d.development {
          Toggle("登录 Mac 时启动 Inko", isOn: Binding(get: { d.login }, set: d.setLogin))
        }
        Text("语音实时发送至百炼，历史仅在此 Mac 加密保存。不会自动发送消息。").font(.caption).foregroundStyle(.secondary)
      }.padding(3)
    }
  }
}
