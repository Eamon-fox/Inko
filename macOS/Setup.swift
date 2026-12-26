import AVFoundation
import Carbon.HIToolbox
import SwiftUI
import ServiceManagement

// Resolve the default once. A later "not registered" can be an explicit user choice.
enum LoginDefault {
  static let key = "loginDefaultEvaluated"

  static func inApplications(_ bundle: URL) -> Bool {
    let path = bundle.resolvingSymlinksInPath().path
    let home = FileManager.default.homeDirectoryForCurrentUser.resolvingSymlinksInPath().path
    return path.hasPrefix("/Applications/") || path.hasPrefix(home + "/Applications/")
  }

  static func apply(profile: AppProfile, bundle: URL, existingUser: Bool,
                    status: SMAppService.Status, defaults: UserDefaults,
                    register: () throws -> Void) rethrows {
    guard profile == .installed, inApplications(bundle), !defaults.bool(forKey: key) else { return }
    defaults.set(true, forKey: key)
    guard !existingUser, status == .notRegistered else { return }
    try register()
  }
}

// Only compare the input source during a user-initiated test. Never store it.
struct ShortcutTest {
  enum State { case idle, waiting, received, passed, conflict, missed }
  private(set) var state = State.idle
  private var source: String?
  private var deadline = 0.0

  static func inputSource() -> String? {
    guard let source = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue(),
      let id = TISGetInputSourceProperty(source, kTISPropertyInputSourceID) else { return nil }
    return Unmanaged<CFString>.fromOpaque(id).takeUnretainedValue() as String
  }

  mutating func start(at now: Double, source: String?) {
    self.source = source
    deadline = now + 10
    state = .waiting
  }
  mutating func update(at now: Double, source: String?, pressed: Bool = false) {
    guard state == .waiting || state == .received else { return }
    if let old = self.source, let source, old != source {
      finish(.conflict)
    } else if pressed {
      state = .received
    } else if now >= deadline && state == .waiting {
      finish(.missed)
    }
  }
  mutating func finish(_ result: State) {
    state = result
    source = nil
  }
}

extension Desk {
  static let guidePage = 4
  static let setupKey = "completedSetup"
  var showingGuide: Bool { page == Self.guidePage && window?.isVisible == true }
  var microphoneHint: String {
    switch micStatus {
    case .authorized: return hasInput ? "已允许" : "没有可用的输入设备，请连接麦克风"
    case .restricted: return "系统限制了录音，请联系设备管理员"
    case .denied: return "录音权限已关闭，请在系统设置中开启"
    default: return "允许录音后才能口述，点击授权不会开始录音"
    }
  }
  var accessHint: String {
    if !trusted {
      return previouslyTrusted ? "原授权已失效，请重新添加当前应用" : "需要授权才能使用全局键和跨应用输入"
    }
    if hotkeyPaused { return "已授权，正式版运行期间暂停监听" }
    return access ? "已授权，按键监听正常" : "已授权，但无法监听按键，请重试或重新添加应用"
  }
  var shortcutHint: String {
    if hotkeyPaused { return "请从菜单栏退出正式版后再测试" }
    if !access { return "请先完成辅助功能授权与按键监听" }
    switch shortcut.state {
    case .idle: return "单独按下再松开。测试时不录音、不联网。"
    case .waiting: return "请在 10 秒内单独按一下 " + keyName + "，不要同时按其他键"
    case .received: return "已收到按键。有没有弹出表情、切换输入法或启动系统听写？"
    case .passed: return "已收到按键，未发现冲突"
    case .conflict: return "按键触发了其他操作，请更换口述键或调整系统快捷键"
    case .missed: return "未收到按键。请退出占用此键的软件，或换键后重试。"
    }
  }
  var canFinishGuide: Bool {
    ready && (shortcut.state == .passed || shortcut.state == .idle) && lastFailure == nil
  }
  var readinessMessage: String {
    if !micOK { return microphoneHint }
    if !hasKey { return keyIssue ?? "请填写阿里云百炼北京地域的 API Key" }
    if hotkeyPaused { return "正式版正在运行，开发版可在应用内试写" }
    if !access { return accessHint }
    if shortcut.state == .conflict || shortcut.state == .missed { return shortcutHint }
    return lastFailure ?? "已就绪"
  }
  var needsHelp: Bool {
    !ready || shortcut.state == .conflict || shortcut.state == .missed || lastFailure != nil
  }
  func readKey() throws -> String {
    do {
      let key = try Vault.key(useInstalled: useInstalledKey)
      hasKey = true
      keyIssue = nil
      return key
    } catch {
      hasKey = false
      keyIssue = (error as? Issue)?.reason == Vault.missingKey ? nil : "钥匙串未能读取，请解锁或允许访问后重新检查"
      throw error
    }
  }
  func recheck() {
    guard !active else { return }
    if trusted && !access { keys.uninstall() }
    check()
    _ = try? readKey()
    message = readinessMessage
    updateIcon()
  }
  func selectShortcut(_ name: String) {
    guard !active, !hotkeyPaused else { return }
    UserDefaults.standard.set(name != "Fn", forKey: "rightOption")
    keyName = name
    keys.pressed = false
    keys.chord = false
    shortcut = ShortcutTest()
    message = readinessMessage
    updateIcon()
  }
  func testShortcut() {
    guard !active, access, !hotkeyPaused else { return }
    shortcut.start(at: current, source: ShortcutTest.inputSource())
    message = "只检查按键，不会录音或发送语音"
  }
  func checkShortcut(pressed: Bool = false) {
    guard shortcut.state == .waiting || shortcut.state == .received else { return }
    let previous = shortcut.state
    var test = shortcut
    test.update(at: current, source: ShortcutTest.inputSource(), pressed: pressed)
    if test.state != previous {
      shortcut = test
      message = shortcutHint
    }
  }
  func endTest() {
    if shortcut.state == .waiting || shortcut.state == .received {
      shortcut = ShortcutTest()
      message = readinessMessage
    }
  }
  func handleShortcut() {
    guard !shouldPauseHotkey else { return }
    if !active && showingGuide && (window.isKeyWindow || shortcut.state == .waiting || shortcut.state == .received) {
      if shortcut.state == .idle { testShortcut() }
      checkShortcut(pressed: true)
      return
    }
    toggle(false)
  }
  @objc func diagnose() {
    guard !active else { return }
    page = Self.guidePage
    check()
    openWindow()
  }
  func windowWillClose(_ notification: Notification) { endTest() }
  func applicationDidBecomeActive(_ notification: Notification) {
    if window != nil {
      refreshLogin()
      check()
    }
  }
  func keyboardSettings() {
    NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.Keyboard-Settings.extension")!)
  }
}

extension Home {
  private func step<Content: View>(_ title: String, _ hint: String, done: Bool,
                                  @ViewBuilder action: () -> Content) -> some View {
    HStack(spacing: 12) {
      Image(systemName: done ? "checkmark.circle.fill" : "circle.dashed")
        .font(.title3).foregroundStyle(done ? Color.green : accent)
      VStack(alignment: .leading, spacing: 3) {
        Text(title).font(.headline)
        Text(hint).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
      }
      Spacer(minLength: 4)
      action().fixedSize()
    }.padding(.vertical, 8)
  }
  @ViewBuilder var loginControl: some View {
    HStack {
      Toggle("登录 Mac 时启动 Inko", isOn: Binding(get: { d.loginStatus == .enabled }, set: d.setLogin))
      if d.loginStatus == .requiresApproval || d.loginFailed || d.loginStatus == .notFound {
        Text(d.loginStatus == .requiresApproval ? "等待系统允许" : "请检查登录项")
          .font(.caption).foregroundStyle(.secondary)
        Button("打开登录项") { SMAppService.openSystemSettingsLoginItems() }.buttonStyle(.link)
      }
    }
  }

  @ViewBuilder var guide: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 4) {
        step("麦克风", d.microphoneHint, done: d.micOK) {
          if !d.micOK {
            Button(d.micStatus == .notDetermined ? "允许麦克风" : "打开设置") { d.allowMic() }
              .disabled(d.micStatus == .restricted)
          }
        }
        Divider()
        step("阿里云百炼 · 北京地域", d.hasKey ? "已读取，可测试连接或试写" :
               d.keyIssue ?? "填写 API Key，用于云端语音识别", done: d.hasKey) {
          Button("模型设置") { d.page = 3 }
        }
        keyEditor
        Divider()
        step("辅助功能", d.accessHint, done: d.trusted && (d.access || d.hotkeyPaused)) {
          if !d.trusted || (!d.access && !d.hotkeyPaused) { Button("打开辅助功能") { d.allowAccess() } }
        }
        if !d.trusted || (!d.access && !d.hotkeyPaused) {
          VStack(alignment: .leading, spacing: 6) {
            Text("请开启「" + Bundle.main.bundleURL.lastPathComponent + "」。若已开启仍无效，选中旧条目点减号，再用加号添加当前应用，返回后重新检查。")
              .fixedSize(horizontal: false, vertical: true)
            Button("在访达中定位当前应用") {
              NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.bundleURL])
            }.buttonStyle(.link)
          }.font(.callout).padding(10).frame(maxWidth: .infinity, alignment: .leading)
            .background(accent.opacity(0.08), in: RoundedRectangle(cornerRadius: 8))
        }
        Divider()
        step("口述键 · " + d.keyName, d.shortcutHint, done: d.shortcut.state == .passed) {
          if d.shortcut.state == .waiting {
            Button("取消测试") { d.endTest() }
          } else {
            Button("测试按键") { d.testShortcut() }.disabled(!d.access || d.hotkeyPaused)
          }
        }
        if d.shortcut.state == .received {
          HStack {
            Button("没有，按键正常") {
              d.checkShortcut()
              if d.shortcut.state == .received { d.shortcut.finish(.passed) }
              d.message = d.readinessMessage
            }.buttonStyle(.borderedProminent)
            Button("有冲突") { d.shortcut.finish(.conflict); d.message = d.readinessMessage }
          }.padding(.leading, 30)
        }
        if d.keyName == "Fn" || d.shortcut.state == .missed || d.shortcut.state == .conflict {
          VStack(alignment: .leading, spacing: 6) {
            if d.keyName == "Fn" {
              Text("Fn 若弹出表情、切换输入法或启动听写，可将「按下 Fn 键时」或地球仪键设为「不执行任何操作」。")
                .fixedSize(horizontal: false, vertical: true)
            }
            HStack {
              let other = d.keyName == "Fn" ? "右 Option" : "Fn"
              Button("改用" + other) { d.selectShortcut(other); d.testShortcut() }
                .disabled(d.hotkeyPaused)
              Button("打开键盘设置") { d.keyboardSettings() }
            }
          }.font(.callout).padding(.leading, 30)
        }
        if !d.development {
          Divider()
          loginControl
        }
        Divider()
        step("试说一句", d.lastFailure ?? (d.trialSucceeded ? "已成功识别" :
               "在口述页点「在这里试写」。语音会发送至阿里云百炼并按量计费。"),
             done: d.trialSucceeded && d.lastFailure == nil) {
          Button("去试写") { d.page = 0 }.disabled(!d.trialReady)
        }
      }.padding(.horizontal, 4)
    }
    HStack {
      Button("重新检查") { d.recheck() }
      Spacer()
      Button(d.canFinishGuide ? "完成并开始使用" : "稍后设置") {
        if d.canFinishGuide { d.completeSetup() }
        d.page = 0
        d.message = d.readinessMessage
      }.buttonStyle(.borderedProminent)
    }
  }
}
