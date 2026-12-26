import Cocoa

// Copy eager data only. Never put the previous clipboard on disk.
struct Clipboard {
  let board: NSPasteboard
  let revision: Int
  private let saved: [NSPasteboardItem]?

  private static func snapshot(_ board: NSPasteboard) -> [NSPasteboardItem]? {
    guard let source = board.pasteboardItems else { return nil }
    var items = [NSPasteboardItem]()
    var remaining = 32 * 1024 * 1024
    for old in source {
      let item = NSPasteboardItem()
      guard !old.types.isEmpty else { return nil }
      for type in old.types {
        guard let bytes = old.data(forType: type), bytes.count <= remaining,
          item.setData(bytes, forType: type) else { return nil }
        remaining -= bytes.count
      }
      items.append(item)
    }
    return items
  }

  init?(_ text: String, preserving: Bool, board: NSPasteboard = .general) {
    self.board = board
    let start = board.changeCount
    saved = preserving ? Self.snapshot(board) : nil
    guard board.changeCount == start else { return nil }
    board.prepareForNewContents(with: .currentHostOnly)
    let copied = board.setString(text, forType: .string)
    revision = board.changeCount
    if !copied { restore(); return nil }
  }
  var current: Bool { board.changeCount == revision }
  @discardableResult func restore() -> Bool {
    guard let saved, current else { return false }
    board.prepareForNewContents(with: .currentHostOnly)
    return saved.isEmpty || board.writeObjects(saved)
  }
}

protocol PasteTarget {
  var value: String? { get }
  func matches() -> Bool
  func paste(ifCurrent: () -> Bool) -> Bool
}
extension Focus: PasteTarget {}

enum Delivery {
  case written, copied, unverified, clipboardChanged, failed, blocked, trial
  var note: String {
    switch self {
    case .written: return "已输入"
    case .copied: return "已复制，按 ⌘V 粘贴"
    case .unverified: return "已尝试粘贴，请先检查输入框（已复制）"
    case .clipboardChanged: return "请先检查输入框，成稿可从历史复制"
    case .failed: return "复制失败，请从历史复制"
    case .blocked: return "异常，请核对历史"
    case .trial: return "试写完成"
    }
  }

  // Require a possible single insertion/selection replacement. Shared prefix
  // and suffix may overlap the new text (e.g. repeated terms).
  static func confirmed(_ before: String, _ after: String, _ text: String) -> Bool {
    func normalized(_ s: String) -> String {
      s.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n")
    }
    let a = normalized(before), b = normalized(after), t = normalized(text)
    guard a != b, !t.isEmpty else { return false }
    if a.isEmpty { return b == t }
    let rest = b.utf16.count - t.utf16.count
    guard rest >= 0 && rest <= a.utf16.count else { return false }
    func common<S: Sequence>(_ x: S, _ y: S) -> Int where S.Element == UInt16 {
      var count = 0
      for (l, r) in zip(x, y) {
        if l != r || count == rest { break }
        count += 1
      }
      return count
    }
    let left = common(a.utf16, b.utf16)
    let right = common(a.utf16.reversed(), b.utf16.reversed())
    guard left + right >= rest else { return false }
    let range = NSRange(location: rest - right, length: left + right - rest + t.utf16.count)
    return (b as NSString).range(of: t, options: .literal, range: range).location != NSNotFound
  }

  // A single paste avoids duplicating text when an editor accepts input but cannot
  // report its new value. Unverified results stay available for a manual paste.
  static func deliver(_ text: String, to target: PasteTarget?, board: NSPasteboard = .general,
                      completion: @escaping (Delivery) -> Void) {
    let focus = target.flatMap { $0.matches() ? $0 : nil }
    let before = focus?.value
    guard let clip = Clipboard(text, preserving: before != nil, board: board) else {
      completion(.failed)
      return
    }
    guard let focus, focus.paste(ifCurrent: { clip.current }) else {
      completion(clip.current ? .copied : .failed)
      return
    }

    // The key event is asynchronous. Even when readback is unavailable or focus
    // disappears, let the editor finish before showing an inconclusive result.
    Task { @MainActor in
      if await verify(focus, before: before, text: text) {
        clip.restore()
        completion(.written)
      } else {
        completion(clip.current ? .unverified : .clipboardChanged)
      }
    }
  }

  private static func verify(_ focus: PasteTarget, before: String?, text: String) async -> Bool {
    let start = ContinuousClock.now
    let checks = [80, 180, 320, 520, 800, 1200]
    let deadline = start + .milliseconds(checks.last!)
    if let before {
      for ms in checks {
        try? await Task.sleep(until: start + .milliseconds(ms), clock: .continuous)
        guard focus.matches() else { break }
        if let value = focus.value, confirmed(before, value, text), focus.matches() {
          return true
        }
        if ContinuousClock.now >= deadline { break }
      }
    }
    try? await Task.sleep(until: deadline, clock: .continuous)
    return false
  }
}
