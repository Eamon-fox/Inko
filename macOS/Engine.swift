import AVFoundation
import CryptoKit
import Foundation
import Security

struct Issue: LocalizedError {
  let reason: String
  init(_ s: String) { reason = s }
  var errorDescription: String? { reason }
}

enum AppProfile: String {
  case installed = "local.voiceink.mac"
  case development = "local.voiceink.preview"

  #if VOICEINK_DEV
  static let current = AppProfile.development
  #else
  static let current = AppProfile.installed
  #endif

  var dataFolder: String { self == .development ? "VoiceInkDev" : "VoiceInkLab" }
  var title: String { self == .development ? "Inko 开发版" : "Inko" }
  func pausesHotkey(installedRunning: Bool) -> Bool {
    self == .development && installedRunning
  }
  func keySource(useInstalled: Bool) -> AppProfile {
    useInstalled ? .installed : self
  }
}

enum Vault {
  static let missingKey = "请先设置阿里云百炼 API Key"
  static func query(_ name: String, profile: AppProfile = .current) -> [String: Any] {
    [
      kSecClass as String: kSecClassGenericPassword,
      kSecAttrService as String: profile.rawValue, kSecAttrAccount as String: name,
    ]
  }
  static func read(_ name: String, profile: AppProfile = .current) throws -> Data? {
    var q = query(name, profile: profile)
    q[kSecReturnData as String] = true
    var result: CFTypeRef?
    let status = SecItemCopyMatching(q as CFDictionary, &result)
    if status == errSecItemNotFound { return nil }
    guard status == errSecSuccess else { throw Issue("无法打开钥匙串 (\(status))") }
    return result as? Data
  }
  static func put(_ name: String, _ data: Data) throws {
    var q = query(name)
    q[kSecValueData as String] = data
    let result = SecItemAdd(q as CFDictionary, nil)
    let status =
      result == errSecDuplicateItem
      ? SecItemUpdate(query(name) as CFDictionary, [kSecValueData as String: data] as CFDictionary)
      : result
    guard status == errSecSuccess else { throw Issue("钥匙串写入失败 (\(status))") }
  }
  static func key(useInstalled: Bool = false) throws -> String {
    let source = AppProfile.current.keySource(useInstalled: useInstalled)
    guard let data = try read("dashscope", profile: source), let key = String(data: data, encoding: .utf8),
      key.hasPrefix("sk-")
    else { throw Issue(missingKey) }
    return key
  }
  static func checkedKey(_ value: String) throws -> String {
    let key = value.trimmingCharacters(in: .whitespacesAndNewlines)
    guard key.range(of: "^sk-[a-zA-Z0-9_.-]{10,300}$", options: .regularExpression) != nil else {
      throw Issue("请检查密钥格式")
    }
    return key
  }
  static func save(_ value: String) throws {
    let key = try checkedKey(value)
    try put("dashscope", Data(key.utf8))
  }
  static func historyKey() throws -> SymmetricKey {
    if let d = try read("history") { return SymmetricKey(data: d) }
    let k = SymmetricKey(size: .bits256)
    try put("history", k.withUnsafeBytes { Data($0) })
    return k
  }
}
struct Entry: Codable, Identifiable {
  var id = UUID()
  var date = Date()
  let text: String
  let delay: Double
  let note: String
  var termCount: Int? = nil
  var inputTokens: Int? = nil
}
enum Local {
  static let dir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(
    "Library/Application Support/" + AppProfile.current.dataFolder)
  static let dict = dir.appendingPathComponent("words.json")
  static let history = dir.appendingPathComponent("history.enc")
  static let starter: [String] = {
    guard let url = Bundle.main.url(forResource: "lab", withExtension: "txt"),
      let value = try? String(contentsOf: url, encoding: .utf8) else { return [] }
    return value.split(whereSeparator: { $0.isNewline }).map(String.init)
  }()
  static func words(at url: URL = dict) throws -> [String] {
    // A saved empty list is an explicit deletion.
    guard FileManager.default.fileExists(atPath: url.path) else { return starter }
    return try JSONDecoder().decode([String].self, from: Data(contentsOf: url))
  }
  static func write(_ d: Data, to url: URL) throws {
    try FileManager.default.createDirectory(
      at: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    try d.write(to: url, options: .atomic)
    try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
  }
  static func entries() throws -> [Entry] {
    guard FileManager.default.fileExists(atPath: history.path) else { return [] }
    let box = try AES.GCM.SealedBox(combined: Data(contentsOf: history))
    return try JSONDecoder().decode(
      [Entry].self, from: AES.GCM.open(box, using: Vault.historyKey()))
  }
  static func store(_ items: [Entry]) throws {
    let box = try AES.GCM.seal(JSONEncoder().encode(items), using: Vault.historyKey())
    guard let data = box.combined else { throw Issue("历史加密失败") }
    try write(data, to: history)
  }
}

enum SpeechModel {
  static let defaultID = "qwen-audio-3.1-asr-flash-message"
  static let key = "messageModelID"

  static func normalized(_ input: String) -> String? {
    let id = input.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !id.lowercased().hasPrefix("sk-"),
      id.range(of: #"^[A-Za-z0-9][A-Za-z0-9._:-]*\z"#, options: .regularExpression) != nil
    else { return nil }
    return id
  }

  static func saved(in defaults: UserDefaults = .standard) -> String {
    defaults.string(forKey: key).flatMap(normalized) ?? defaultID
  }

  static func save(_ input: String, in defaults: UserDefaults = .standard) throws -> String {
    guard let id = normalized(input) else { throw Issue("请填写模型 ID，不能填密钥、网址或空格") }
    defaults.set(id, forKey: key)
    return id
  }
}

enum RecordingLimit: Int, CaseIterable {
  case fiveMinutes = 300, tenMinutes = 600, fifteenMinutes = 900, thirtyMinutes = 1800

  static let key = "recordingLimitSeconds"
  static func saved(in defaults: UserDefaults = .standard) -> RecordingLimit {
    RecordingLimit(rawValue: defaults.integer(forKey: key)) ?? .tenMinutes
  }

  // Leave time for the final result and let our watchdog report a timeout first.
  var watchdogSeconds: UInt64 { UInt64(rawValue + 20) }
  var requestTimeout: TimeInterval { TimeInterval(rawValue + 30) }
  var resourceTimeout: TimeInterval { TimeInterval(rawValue + 40) }
}

final class Stream: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
  let recordingLimit: RecordingLimit
  private let modelID: String
  private let socket: URLSessionWebSocketTask
  private let session: URLSession
  private let id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
  private let chunks: AsyncStream<Data>
  private let input: AsyncStream<Data>.Continuation
  private var work: Task<Void, Never>?
  private var watchdog: Task<Void, Never>?
  private var callback: ((Result<String, Error>) -> Void)?
  init(key: String, recordingLimit: RecordingLimit = .tenMinutes, modelID: String = SpeechModel.saved()) {
    self.recordingLimit = recordingLimit
    self.modelID = modelID
    var req = URLRequest(url: URL(string: "wss://dashscope.aliyuncs.com/api-ws/v1/inference")!)
    req.setValue("Bearer " + key, forHTTPHeaderField: "Authorization")
    let config = URLSessionConfiguration.ephemeral
    config.timeoutIntervalForRequest = recordingLimit.requestTimeout
    config.timeoutIntervalForResource = recordingLimit.resourceTimeout
    config.httpShouldSetCookies = false
    session = URLSession(configuration: config)
    socket = session.webSocketTask(with: req)
    (chunks, input) = AsyncStream<Data>.makeStream()
    super.init()
    socket.delegate = self
  }
  func urlSession(
    _ session: URLSession, task: URLSessionTask,
    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
    completionHandler: @escaping (URLRequest?) -> Void
  ) { completionHandler(nil) }
  func send(_ action: String, _ payload: [String: Any]) async throws {
    let data = try JSONSerialization.data(
      withJSONObject: [
        "header": ["action": action, "task_id": id, "streaming": "duplex"], "payload": payload,
      ] as [String: Any])
    try await socket.send(.string(String(decoding: data, as: UTF8.self)))
  }
  func read() async throws -> (String, [String: Any]) {
    let message = try await socket.receive()
    let data: Data
    switch message {
    case .data(let d): data = d
    case .string(let s): data = Data(s.utf8)
    @unknown default: throw Issue("未知响应")
    }
    return try Self.decode(data)
  }
  static func decode(_ data: Data) throws -> (String, [String: Any]) {
    guard let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
      let h = json["header"] as? [String: Any], let event = h["event"] as? String
    else { throw Issue("返回格式错误") }
    if event == "task-failed" {
      throw rejection(h["error_code"] as? String ?? "")
    }
    return (event, json["payload"] as? [String: Any] ?? [:])
  }
  // Report only local descriptions. Never surface raw server replies or headers.
  static func rejection(_ code: String, status: Int? = nil) -> Issue {
    let lower = code.lowercased()
    if status == 429 || lower.contains("throttl") || lower.contains("ratelimit") {
      return Issue("请求过于频繁，请稍后重试")
    }
    if status == 402 || lower.contains("quota") || lower.contains("arrear") || lower.contains("balance") {
      return Issue("请检查阿里云百炼账户余额和模型额度")
    }
    if status == 401 || lower.contains("apikey") || lower.contains("authentication") {
      return Issue("密钥验证失败，请确认使用北京地域的完整 API Key")
    }
    if status == 403 || ["auth", "access", "denied", "permission"].contains(where: lower.contains) {
      return Issue("没有访问权限，请检查密钥所属地域和模型授权")
    }
    if lower.contains("model") || lower.contains("parameter") || status == 400 {
      return Issue("请检查模型 ID 是否存在并兼容 Message 语音识别")
    }
    return Issue("阿里云百炼拒绝请求，请检查密钥、模型 ID 和额度")
  }
  private(set) var termCount = 0
  private(set) var inputTokens: Int?
  func runPayload(words: HintSnapshot, polish: Bool) -> [String: Any] {
    var params: [String: Any] = [
      "sample_rate": 16000, "format": "pcm", "disfluency_removal_enabled": polish,
      "intermediate_result_enabled": false,
    ]
    let terms = words.terms
    if !terms.isEmpty { params["vocabulary"] = terms }
    return [
      "model": modelID, "task_group": "audio", "task": "asr",
      "function": "recognition", "parameters": params, "input": [String: String](),
    ]
  }
  func run(words: HintSnapshot, polish: Bool, probeOnly: Bool) async throws -> String {
    termCount = words.terms.count
    try await send("run-task", runPayload(words: words, polish: polish))
    guard try await read().0 == "task-started" else { throw Issue("阿里云百炼未启动") }
    // Stop before starting the PCM sender. complete() closes the test socket.
    if probeOnly { return "" }
    let sender = Task {
      do {
        for await chunk in chunks {
          try Task.checkCancellation()
          try await socket.send(.data(chunk))
        }
        try Task.checkCancellation()
        try await send("finish-task", ["input": [String: String]()])
      } catch {
        socket.cancel(with: .goingAway, reason: nil)
        throw error
      }
    }
    defer { sender.cancel() }
    var pieces = [Int: String]()
    while true {
      let (event, payload) = try await read()
      if let usage = payload["usage"] as? [String: Any], let n = usage["input_tokens"] as? Int {
        inputTokens = n
      }
      if event == "task-finished" {
        guard inputFinished else { throw Issue("识别提前结束") }
        try await sender.value
        let result = pieces.keys.sorted().compactMap { pieces[$0] }.joined()
        guard !result.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
          throw Issue("没有听清")
        }
        return result
      }
      if let output = payload["output"] as? [String: Any],
        let s = output["sentence"] as? [String: Any],
        s["heartbeat"] as? Bool != true, let i = s["sentence_id"] as? Int,
        s["sentence_end"] as? Bool ?? (s["end_time"] is NSNumber), let t = s["text"] as? String
      {
        pieces[i] = t
      }
    }
  }
  private let lock = NSLock()
  private var ended = false
  var inputFinished: Bool { lock.withLock { ended } }
  func push(_ d: Data) { input.yield(d) }
  func testConnection(polish: Bool, completion: @escaping (Result<String, Error>) -> Void) {
    start(HintSnapshot(), polish, probeOnly: true, completion: completion)
  }
  func start(
    _ words: HintSnapshot, _ polish: Bool, probeOnly: Bool = false, completion: @escaping (Result<String, Error>) -> Void
  ) {
    callback = completion
    work = Task {
      do {
        socket.resume()
        let r = try await run(words: words, polish: polish, probeOnly: probeOnly)
        DispatchQueue.main.async { self.complete(.success(r)) }
      } catch {
        let status = (socket.response as? HTTPURLResponse)?.statusCode
        let reason: Error
        if let status, status >= 400 {
          reason = Self.rejection("", status: status)
        } else if probeOnly && !(error is Issue) {
          reason = Issue("无法连接阿里云百炼，请检查网络后重试")
        } else { reason = error }
        DispatchQueue.main.async { self.complete(.failure(reason)) }
      }
    }
    limit(probeOnly ? 8 : recordingLimit.watchdogSeconds)
  }
  func limit(_ seconds: UInt64) {
    watchdog?.cancel()
    watchdog = Task { [weak self] in
      do { try await Task.sleep(nanoseconds: seconds * 1_000_000_000) } catch { return }
      DispatchQueue.main.async { self?.complete(.failure(Issue("阿里云百炼请求超时"))) }
    }
  }
  func finish() {
    lock.withLock { ended = true }
    input.finish()
    limit(8)
  }
  func cancel() {
    callback = nil
    watchdog?.cancel()
    work?.cancel()
    socket.cancel(with: .goingAway, reason: nil)
    input.finish()
    session.invalidateAndCancel()
  }
  func complete(_ result: Result<String, Error>) {
    let f = callback
    cancel()
    f?(result)
  }
}

final class Mic {
  let engine = AVAudioEngine()
  var active = false
  func start(_ receive: @escaping (Data, Double) -> Void) throws {
    let input = engine.inputNode
    let fmt = input.outputFormat(forBus: 0)
    guard fmt.sampleRate > 0, fmt.channelCount > 0,
      let mono = AVAudioFormat(
        commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: false),
      let converter = AVAudioConverter(from: fmt, to: mono)
    else { throw Issue("麦克风不可用") }
    input.installTap(onBus: 0, bufferSize: AVAudioFrameCount(fmt.sampleRate * 0.06), format: fmt) {
      buffer, _ in
      let size = AVAudioFrameCount(ceil(Double(buffer.frameLength) * 16000 / fmt.sampleRate)) + 64
      guard let pcm = AVAudioPCMBuffer(pcmFormat: mono, frameCapacity: size) else { return }
      var once = false
      var error: NSError?
      let result = converter.convert(to: pcm, error: &error) { _, status in
        if once {
          status.pointee = .noDataNow
          return nil
        }
        once = true
        status.pointee = .haveData
        return buffer
      }
      guard result != .error, let samples = pcm.int16ChannelData?[0], pcm.frameLength > 0 else {
        return
      }
      let n = Int(pcm.frameLength)
      var sum = 0.0
      for i in 0..<n { sum += abs(Double(samples[i])) }
      receive(
        Data(bytes: samples, count: n * 2),
        min(1, sqrt(max(0, sum / Double(n) / 6500 - 0.006) * 2.8)))
    }
    active = true
    engine.prepare()
    do { try engine.start() } catch {
      stop()
      throw error
    }
  }
  func stop() {
    guard active else { return }
    active = false
    engine.inputNode.removeTap(onBus: 0)
    engine.stop()
  }
}
