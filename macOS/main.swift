import AVFoundation
import Cocoa
import CryptoKit
import ServiceManagement

let args = CommandLine.arguments
func finish(_ s: String, _ c: Int32 = 0) -> Never {
  print(s)
  exit(c)
}
if args.contains("--test-development") {
  let profile = AppProfile.current
  precondition(profile == .development && Bundle.main.bundleIdentifier == profile.rawValue)
  precondition(Bundle.main.object(forInfoDictionaryKey: "NSMicrophoneUsageDescription") != nil)
  precondition(Local.dir.lastPathComponent == "VoiceInkDev")
  precondition(AppProfile.installed.dataFolder == "VoiceInkLab")
  precondition(profile.pausesHotkey(installedRunning: true))
  precondition(!profile.pausesHotkey(installedRunning: false))
  precondition(!AppProfile.installed.pausesHotkey(installedRunning: true))
  precondition(profile.keySource(useInstalled: false) == .development)
  precondition(profile.keySource(useInstalled: true) == .installed)
  for name in ["history", "dashscope"] {
    precondition(Vault.query(name)[kSecAttrService as String] as? String == profile.rawValue)
  }
  // No app delegate, event tap, Keychain access or microphone during this check.
  NSApplication.shared.setActivationPolicy(.prohibited)
  let testDesk = Desk()
  testDesk.hotkeyPaused = true
  testDesk.micStatus = .authorized
  precondition(!testDesk.trialReady)
  testDesk.hasKey = true
  precondition(testDesk.trialReady && !testDesk.ready)
  testDesk.access = true
  precondition(testDesk.trialReady && !testDesk.ready)
  testDesk.hotkeyPaused = false
  precondition(testDesk.ready)
  testDesk.micStatus = .denied
  precondition(!testDesk.trialReady && !testDesk.ready)
  finish("OK development profile, hotkey policy and keychain isolation")
}
if args.contains("--test-setup") {
  NSApplication.shared.setActivationPolicy(.prohibited)
  // The real app's login registration and preferences must not change during testing.
  let suite = "Inko.login.tests.\(UUID().uuidString)"
  let defaults = UserDefaults(suiteName: suite)!
  let installed = URL(fileURLWithPath: "/Applications/Inko.app")
  let userApp = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications/Inko.app")
  var registrations = 0
  func launch(_ profile: AppProfile = .installed, bundle: URL = installed,
              existing: Bool = false, status: SMAppService.Status = .notRegistered) {
    LoginDefault.apply(profile: profile, bundle: bundle, existingUser: existing,
                       status: status, defaults: defaults) { registrations += 1 }
  }
  launch(.development)
  launch(bundle: URL(fileURLWithPath: "/Volumes/Inko/Inko.app"))
  launch(bundle: URL(fileURLWithPath: "/Applications-test/Inko.app"))
  precondition(registrations == 0 && !defaults.bool(forKey: LoginDefault.key))
  launch()
  launch()  // User removed the item from System Settings.
  precondition(registrations == 1)
  defaults.removePersistentDomain(forName: suite)
  launch(bundle: userApp)
  precondition(registrations == 2)
  for status in [SMAppService.Status.enabled, .requiresApproval, .notFound] {
    defaults.removePersistentDomain(forName: suite)
    launch(status: status)
    launch()
    precondition(registrations == 2)
  }
  defaults.removePersistentDomain(forName: suite)
  launch(existing: true)
  launch()
  precondition(registrations == 2)
  defaults.removePersistentDomain(forName: suite)
  do {
    try LoginDefault.apply(profile: .installed, bundle: installed, existingUser: false,
                           status: .notRegistered, defaults: defaults) { throw Issue("test") }
    preconditionFailure("Expected a registration error")
  } catch {}
  launch()
  precondition(registrations == 2)
  defaults.removePersistentDomain(forName: suite)
  print("OK login default, opt-out, existing installs, approval, failure and dev isolation")
  for phase in [Phase.idle, .listening, .busy] {
    for development in [false, true] {
      let image = MenuBarIcon.image(phase: phase, development: development)
      precondition(image.size == NSSize(width: 18, height: 18) && image.isTemplate)
      precondition(image.tiffRepresentation != nil)
    }
  }
  precondition(Home.keyURL.host == "bailian.console.aliyun.com" && Home.keyURL.path.hasPrefix("/cn-beijing/"))
  final class TestKeyField: NSTextView {
    let board = NSPasteboard.withUniqueName()
    var pastes = 0
    override func paste(_ sender: Any?) {
      pastes += 1
      if let string = board.string(forType: .string) { insertText(string, replacementRange: selectedRange()) }
    }
  }
  let window = InkoWindow(contentRect: .init(x: 0, y: 0, width: 480, height: 90),
                          styleMask: [.titled], backing: .buffered, defer: false)
  let field = TestKeyField(frame: window.contentView!.bounds)
  field.isFieldEditor = true
  window.contentView?.addSubview(field)
  precondition(window.makeFirstResponder(field))
  let sample = "sk-" + String(repeating: "a", count: 24)
  field.board.setString(sample, forType: .string)
  func command(_ key: String, _ code: UInt16, _ flags: NSEvent.ModifierFlags = .command) -> Bool {
    let event = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: flags,
        timestamp: 0, windowNumber: window.windowNumber, context: nil, characters: key,
        charactersIgnoringModifiers: key, isARepeat: false, keyCode: code)!
    return window.performKeyEquivalent(with: event)
  }
  field.string = "old"
  precondition(command("a", 0))
  precondition(command("v", 9) && field.pastes == 1 && field.string == sample)
  precondition(!command("v", 9, [.command, .control]) && field.pastes == 1)
  let secure = NSSecureTextField(frame: window.contentView!.bounds)
  window.contentView?.addSubview(secure)
  secure.stringValue = "old"
  precondition(window.makeFirstResponder(secure))
  precondition(command("a", 0))
  let editor = window.firstResponder as! NSTextView
  precondition(editor.selectedRange().length == 3)
  precondition(editor.readSelection(from: field.board) && editor.string == sample)
  field.board.releaseGlobally()
  precondition((try? Vault.checkedKey(" " + sample + "\n")) == sample)
  precondition((try? Vault.checkedKey("invalid")) == nil)
  let desk = Desk()
  desk.previouslyTrusted = true
  desk.applyPermissions(trust: false, listening: false, mic: .denied, input: true, paused: false)
  precondition(!desk.trialReady && desk.accessHint.contains("失效"))
  desk.hasKey = true
  desk.applyPermissions(trust: true, listening: false, mic: .authorized, input: true, paused: false)
  precondition(desk.trialReady && !desk.ready && desk.accessHint.contains("无法监听"))
  desk.applyPermissions(trust: true, listening: true, mic: .authorized, input: true, paused: false)
  precondition(desk.ready && desk.canFinishGuide)
  desk.shortcut.start(at: 0, source: "first")
  desk.shortcut.update(at: 1, source: "first", pressed: true)
  precondition(desk.shortcut.state == .received && !desk.canFinishGuide)
  desk.shortcut.update(at: 2, source: "second")
  precondition(desk.shortcut.state == .conflict && desk.needsHelp)
  desk.shortcut.start(at: 5, source: nil)
  desk.shortcut.update(at: 15, source: nil)
  precondition(desk.shortcut.state == .missed && desk.stream == nil && desk.mic == nil)
  desk.shortcut.start(at: 20, source: nil)
  desk.shortcut.update(at: 21, source: nil, pressed: true)
  desk.shortcut.finish(.passed)
  precondition(desk.canFinishGuide)
  desk.micStatus = .restricted
  precondition(!desk.ready && desk.microphoneHint.contains("限制"))
  desk.applyPermissions(trust: false, listening: false, mic: .authorized, input: false, paused: false)
  precondition(!desk.ready && !desk.trialReady && desk.shortcut.state == .idle)
  finish("OK first run, permissions, input source changes and shortcut timeout")
}
if args.contains("--test-model") {
  let suite = "Inko.tests.\(UUID().uuidString)"
  let defaults = UserDefaults(suiteName: suite)!
  precondition(SpeechModel.saved(in: defaults) == "qwen-audio-3.1-asr-flash-message")
  let custom = "Example-ASR_v2.1-message"
  let saved = try SpeechModel.save("  " + custom + "\n", in: defaults)
  precondition(saved == custom && SpeechModel.saved(in: defaults) == custom)
  for invalid in ["", " ", "two IDs", "sk-example", "https://example.org"] {
    precondition((try? SpeechModel.save(invalid, in: defaults)) == nil)
    precondition(SpeechModel.saved(in: defaults) == custom)
  }
  // Inspect the real run-task payload without starting either socket.
  let first = Stream(key: "fake", modelID: SpeechModel.saved(in: defaults))
  _ = try SpeechModel.save(SpeechModel.defaultID, in: defaults)
  let next = Stream(key: "fake", modelID: SpeechModel.saved(in: defaults))
  let hints = HintSnapshot(["Example": 4])
  var payload = first.runPayload(words: hints, polish: false)
  let baseline = next.runPayload(words: hints, polish: false)
  precondition(payload["model"] as? String == custom)
  precondition(baseline["model"] as? String == SpeechModel.defaultID)
  payload["model"] = SpeechModel.defaultID
  precondition(NSDictionary(dictionary: payload).isEqual(to: baseline))
  let params = first.runPayload(words: HintSnapshot(), polish: true)["parameters"] as! [String: Any]
  precondition(params["vocabulary"] == nil)
  let event = try Stream.decode(Data(#"{"header":{"event":"task-started"}}"#.utf8))
  precondition(event.0 == "task-started")
  for (code, hint) in [("InvalidApiKey", "密钥"), ("AccessDenied", "权限"),
                       ("ModelNotFound", "模型 ID"), ("Throttling", "频繁"), ("QuotaExceeded", "额度")] {
    let reply = ["header": ["event": "task-failed", "error_code": code, "error_message": "private"]]
    do {
      _ = try Stream.decode(JSONSerialization.data(withJSONObject: reply))
      preconditionFailure("Rejected task accepted")
    } catch let error as Issue {
      precondition(error.reason.contains(hint) && !error.reason.contains("private"))
    }
  }
  precondition(Stream.rejection("", status: 401).reason.contains("密钥"))
  first.cancel()
  next.cancel()
  defaults.set("bad id", forKey: SpeechModel.key)
  precondition(SpeechModel.saved(in: defaults) == SpeechModel.defaultID)
  defaults.removePersistentDomain(forName: suite)
  finish("OK Message model settings and payload")
}
if args.contains("--test-recording-limit") {
  let suite = "Inko.tests.\(UUID().uuidString)"
  let defaults = UserDefaults(suiteName: suite)!
  precondition(RecordingLimit.saved(in: defaults).rawValue == 600)
  precondition(RecordingLimit.allCases.map(\.rawValue) == [300, 600, 900, 1800])
  for limit in RecordingLimit.allCases {
    defaults.set(limit.rawValue, forKey: RecordingLimit.key)
    precondition(RecordingLimit.saved(in: defaults) == limit)
    precondition(limit.watchdogSeconds > UInt64(limit.rawValue + 8))
    precondition(limit.requestTimeout > TimeInterval(limit.watchdogSeconds))
    precondition(limit.resourceTimeout > limit.requestTimeout)
  }
  defaults.set(99999, forKey: RecordingLimit.key)
  precondition(RecordingLimit.saved(in: defaults) == .tenMinutes)
  defaults.removePersistentDomain(forName: suite)
  finish("OK recording limits and stream timeouts")
}
if args.contains("--test-clipboard") {
func checkBoard() {
  let p = NSPasteboard.withUniqueName()
  defer { p.releaseGlobally() }
  let one = NSPasteboardItem(), two = NSPasteboardItem()
  one.setString("old", forType:.string)
  one.setData(Data([0,128,255]),forType:.init("local.test.binary"))
  two.setString("second",forType:.string)
  p.clearContents()
  precondition(p.writeObjects([one,two]))
  let x = Clipboard("Inko\n长文字",preserving:true,board:p)!
  precondition(p.string(forType:.string)=="Inko\n长文字")
  precondition(x.restore())
  precondition(p.pasteboardItems?.count==2)
  precondition(p.pasteboardItems?[0].data(forType:.init("local.test.binary"))==Data([0,128,255]))
  precondition(p.pasteboardItems?[1].string(forType:.string)=="second")
  let y = Clipboard("draft",preserving:true,board:p)!
  p.clearContents()
  p.setString("new",forType:.string)
  precondition(!y.restore() && p.string(forType:.string)=="new")
  let z = Clipboard("no focus",preserving:false,board:p)!
  precondition(!z.restore() && p.string(forType:.string)=="no focus")
  precondition(!Delivery.confirmed("上次 XBP1。", "上次 XBP1。补充", "XBP1"))
  precondition(!Delivery.confirmed("A", "A", "A"))
  precondition(Delivery.confirmed("XBP1", "XBP1XBP1", "XBP1"))
  precondition(Delivery.confirmed("前旧后", "前新后", "新"))
  precondition(Delivery.confirmed("前后", "前🧪\r\nβ后", "🧪\nβ"))
  precondition(!Delivery.confirmed("旧的", "新句子外的变化", "新句子"))
  print("clipboard tests passed")
}
checkBoard()

  final class TestEditor: PasteTarget {
    var readable = true
    var focused = true
    var losesFocus = false
    var pastes = 0
    var visibleAt = DispatchTime.distantFuture
    var value: String? {
      guard readable else { return nil }
      // Existing text alone must not confirm a paste during an unrelated edit.
      if pastes == 0 { return "draft here" }
      return DispatchTime.now() >= visibleAt ? "draft heredraft" : "draft here?"
    }
    func matches() -> Bool { focused }
    func paste(ifCurrent: () -> Bool) -> Bool {
      guard focused, ifCurrent() else { return false }
      pastes += 1
      visibleAt = .now() + .milliseconds(720)
      if losesFocus { focused = false }
      return true
    }
  }
  func checkDelivery() {
    precondition(Focus.isEditor(role: "AXGroup", editable: nil, writableSelection: true))
    precondition(!Focus.isEditor(role: "AXGroup", editable: nil, writableSelection: false))
    precondition(!Focus.isEditor(role: "AXTextArea", editable: false, writableSelection: true))
    precondition(!Focus.isEditor(role: "AXButton", editable: nil, writableSelection: true))

    let board = NSPasteboard.withUniqueName()
    defer { board.releaseGlobally() }
    func attempt(_ editor: TestEditor, expected: Delivery, afterSend: () -> Void = {}) {
      board.clearContents()
      board.setString("original", forType: .string)
      var results: [Delivery] = []
      Delivery.deliver("draft", to: editor, board: board) { results.append($0) }
      if expected == .copied {
        precondition(results == [.copied] && editor.pastes == 0)
        return
      }
      precondition(editor.pastes == 1 && results.isEmpty)
      afterSend()
      RunLoop.main.run(until: Date().addingTimeInterval(0.55))
      precondition(results.isEmpty)
      RunLoop.main.run(until: Date().addingTimeInterval(0.95))
      precondition(results == [expected] && editor.pastes == 1)
      let saved = expected == .written ? "original" : (expected == .clipboardChanged ? "new" : "draft")
      precondition(board.string(forType: .string) == saved)
    }
    let missing = TestEditor()
    missing.focused = false
    attempt(missing, expected: .copied)
    attempt(TestEditor(), expected: .written)
    let unreadable = TestEditor()
    unreadable.readable = false
    attempt(unreadable, expected: .unverified)
    let lost = TestEditor()
    lost.losesFocus = true
    attempt(lost, expected: .clipboardChanged) {
      board.clearContents()
      board.setString("new", forType: .string)
    }
  }
  checkDelivery()
  finish("OK clipboard and paste confirmation")
}
if args.contains("--test-hints") {
  let temp = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
  let seed = try Local.words(at: temp)
  precondition(seed.contains("sgRNA") && seed.contains("qPCR"))
  let first = Ranking(seed, [], [:], []).select()
  precondition(first["sgRNA"] == 2 && first.count <= 6)
  try Data("[]".utf8).write(to: temp)
  let cleared = try Local.words(at: temp)
  try FileManager.default.removeItem(at: temp)
  precondition(cleared.isEmpty && Ranking(cleared, [], [:], []).select().isEmpty)
  let lab = ["sgRNA", "dTAG", "MSR-seq", "XBP1", "XBP1s", "mM", "nm",
             "RTCB", "RTCB-dTAG", "trans-splicing", "splicing", "HNRNPU", "HNRNPUL1"]
  var model = Ranking(lab, [], [:], [])
  let lex = model.lex
  precondition(lex.match("5 mm 和 480 nM").isEmpty)
  precondition(lex.match("5mM 和 480nm") == ["nm","mM"])
  precondition(lex.match("RTCB-dTAG 和 trans-splicing") == ["trans-splicing","RTCB-dTAG"])
  precondition(lex.match("RTCB-dTAG 和 RTCB") == ["RTCB","RTCB-dTAG"])
  for (old, new, expected) in [
    ("sgrna","sgRNA","sgRNA"), ("dtag","dTAG","dTAG"), ("msr-seq","MSR-seq","MSR-seq"),
    ("XBP1s","XBP1","XBP1"), ("HNRNPUL1","HNRNPU","HNRNPU"),
    ("XBP1s 和 XBP1","XBP1s 和 XBP1s","XBP1s"),
    ("mm","mM",""), ("XBP1s","XBP",""), ("sgRNA","sgrna",""),
    ("sgrna 和 dtag","sgRNA 和 dTAG","")
  ] {
    let result = CorrectionTrace.replacement("比较 " + old + " 的图。", "比较 " + new + " 的图。", lex)
    precondition((result ?? "") == expected, old)
  }
  let now = Date()
  let cached = RecentContext(lex, title: "Zotero", body: "比较 XBP1。", time: now)
  precondition(model.select(context: [cached], now: now.addingTimeInterval(301))["MSR-seq"] == 2)
  precondition(model.select(context: [cached], now: now.addingTimeInterval(1801))["MSR-seq"] == nil)
  var fixed = CorrectionTrace("比较 XBP1。", lex, 0)
  _ = fixed.sample("比较 XBP1。", 0.1)
  _ = fixed.sample("比较 XBP1s。", 1)
  precondition(fixed.removed == ["XBP1"] && fixed.term == "XBP1s")
  model.observe("比较 XBP1。", now)
  model.suppress(fixed.removed, now: now)
  model.edits["XBP1s"] = now
  model.record("XBP1s", now)
  let next = model.select(context: [cached])
  precondition(next["XBP1"] == nil && next["XBP1s"] == 4)
  precondition(model.select(now: now.addingTimeInterval(1801))["XBP1"] != nil)
  model.observe("XBP1 和 XBP1s", now)
  precondition(model.select()["XBP1"] != nil)
  _ = fixed.sample("比较 XBP1。", 2)
  precondition(fixed.term == nil && fixed.removed.isEmpty)
  let crowded = (1...25).map { String(format:"term%03d", $0) }
  let busy = Ranking(crowded + lab, [], ["sgRNA": now], [])
  let hints = busy.select(context: [RecentContext(busy.lex, title: "", body: crowded.joined(separator:" "))])
  precondition(hints["sgRNA"] == 4 && hints["term025"] == 4 && hints["term001"] == nil)
  let names = ["DeepSeek", "config.yaml", "API", "RNA", "PPT", "Codex", "RTCB", "项目名"]
  let r = Ranking(names, [], [:], [])
  precondition(r.select("", "OpenAPI Api2").isEmpty)
  precondition(r.select("", "调用api和项目名") == ["API":4, "项目名":4])
  precondition(r.select("Code")["config.yaml"] == 2 && r.select("Code")["RNA"] == nil)
  precondition(r.select("Zotero")["RNA"] == 2 && r.select("PowerPoint")["PPT"] == 2)
  let base = "请先帮我看看迪普西克的价格。"
  let after = base.replacingOccurrences(of:"迪普西克",with:"DeepSeek")
  let cases: [(String,String,String?)] = [
    (base,after,"DeepSeek"), ("研究一下 RTC 的问题","研究一下 RTCB 的问题","RTCB"),
    ("请再看看 RTC。","请再看看 RTCB。","RTCB"),
    ("打开 config.yam 文件","打开 config.yaml 文件","config.yaml"),
    ("这个 Open AI 的模型如何","这个 OpenAI 的模型如何","OpenAI"),
    ("把这个换成深度模型。","把这个换成QwenMax。","QwenMax"),
    (base,base + " DeepSeek",nil), (base,"换一整个句子。",nil),
    (base,"请先帮我看看sk-TestExample的价格。",nil), (base,"",nil),
    ("请分析RTC","请分析RTC and more",nil)]
  for (i,c) in cases.enumerated() {
    precondition(CorrectionTrace.replacement(c.0,c.1,r.lex) == c.2, "correction case \(i)")
  }
  var trace = CorrectionTrace(base,r.lex,0)
  precondition(trace.sample("前段"+base+"后段",0.1))
  precondition(trace.sample("前段"+after+"后段",2) && trace.term == "DeepSeek" && trace.deadline == 17)
  precondition(trace.sample("前段"+base+"后段",3) && trace.term == nil)
  precondition(!trace.sample("改变"+base+"后段",4))
  let many = (0..<1600).map { "词典\($0)" }
  let selected = Ranking(many,[],[:],many).select("",many.suffix(100).joined(separator:" "))
  precondition(selected["词典1599"] == 4 && selected.count <= 30 && selected.keys.reduce(0) { $0+$1.utf8.count+3 } <= 200)
  let boost = Ranking(names,[],["Codex":Date()],[])
  precondition(boost.select()["Codex"] == 4 && boost.select(now:Date().addingTimeInterval(8*86400))["Codex"] == 2)
  finish("OK profiles, limits, corrections, undo, expiry")
}
if args.contains("--import-key") {
  do {
    let key = String(decoding: FileHandle.standardInput.readDataToEndOfFile(), as: UTF8.self)
      .trimmingCharacters(in: .whitespacesAndNewlines)
    try Vault.save(key)
    guard try Vault.key() == key else { throw Issue("无法验证") }
    finish("Keychain verified")
  } catch { finish(error.localizedDescription, 1) }
}
if args.contains("--test-cloud") {
  do {
    let bytes = FileHandle.standardInput.readDataToEndOfFile()
    guard !bytes.isEmpty, bytes.count <= 600000 else { finish("invalid audio", 2) }
    let words = try Local.words()
    let client = Stream(key: try Vault.key())
    var t = 0.0
    let rank = Ranking(words, try Local.entries(), try Local.priorities(), Local.preferred)
    client.start(HintSnapshot(rank.select()), true) { outcome in
      switch outcome {
      case .success(let result):
        let dt = ProcessInfo.processInfo.systemUptime - t
        finish(
          "OK terms=\(client.termCount) inputTokens=\(client.inputTokens ?? -1) tail=\(String(format:"%.3f",dt))s response=\(result.prefix(140))"
        )
      case .failure(let error): finish(error.localizedDescription, 1)
      }
    }
    Task { @MainActor in
      for i in stride(from: 0, to: bytes.count, by: 2560) {
        try await Task.sleep(nanoseconds: 80_000_000)
        client.push(bytes.subdata(in: i..<min(i + 2560, bytes.count)))
      }
      t = ProcessInfo.processInfo.systemUptime
      client.finish()
    }
    dispatchMain()
  } catch { finish(error.localizedDescription, 1) }
}
if args.contains("--check") {
  let names = try Local.words()
  let configured = (try? Vault.key()) != nil
  let mic = AVCaptureDevice.authorizationStatus(for: .audio)
  print(
    "dictionary=\(names.count) key=\(configured) mic=\(mic.rawValue) AX=\(AXIsProcessTrusted())"
  )
  let text = "  ppt.py，迪普西克\n\n  time out"
  let entries = [Entry(text: text, delay: 0.2, note: "test")]
  guard let key = try? Vault.historyKey() else {
    finish("Keychain not available in this session", 2)
  }
  let cipher = try AES.GCM.seal(JSONEncoder().encode(entries), using: key)
  let back = try JSONDecoder().decode([Entry].self, from: AES.GCM.open(cipher, using: key))
  precondition(back.first?.text == text)
  let keys = Keys()
  var toggles = 0
  keys.onToggle = { toggles += 1 }
  func testEvent(_ type: CGEventType, _ key: CGKeyCode, _ flags: CGEventFlags) {
    let e = CGEvent(keyboardEventSource: nil, virtualKey: key, keyDown: true)!
    e.flags = flags
    _ = keys.handle(type, e)
  }
  let flag: CGEventFlags = keys.key == 63 ? .maskSecondaryFn : .maskAlternate
  for combo in [false, true, false] {
    testEvent(.flagsChanged, CGKeyCode(keys.key), flag)
    if combo { testEvent(.keyDown, 49, flag) }
    testEvent(.flagsChanged, CGKeyCode(keys.key), [])
  }
  RunLoop.main.run(until: Date().addingTimeInterval(0.1))
  precondition(toggles == 2)
  finish("checks: hotkey chord exclusion, history roundtrip OK")
}
let app = NSApplication.shared
if NSRunningApplication.runningApplications(withBundleIdentifier: AppProfile.current.rawValue).contains(
  where: { $0.processIdentifier != getpid() })
{
  exit(0)
}
let desk = Desk()
app.setActivationPolicy(.accessory)
app.delegate = desk
app.run()
