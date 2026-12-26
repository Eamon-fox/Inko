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

enum Delivery {
  case written, copied, unverified, failed, blocked, trial
  var note: String {
    switch self {
    case .written: return "已输入"
    case .copied: return "已复制，按 ⌘V 粘贴"
    case .unverified: return "已复制，若未输入请按 ⌘V"
    case .failed: return "复制失败，请从历史复制"
    case .blocked: return "异常，请核对历史"
    case .trial: return "试写完成"
    }
  }

  // A single paste avoids duplicating text when an editor accepts input but cannot
  // report its new value. Unverified results stay available for a manual paste.
  static func deliver(_ text: String, to target: Focus?, completion: @escaping (Delivery) -> Void) {
    let focus = target.flatMap { $0.matches() ? $0 : nil }
    let before = focus?.value
    guard let clip = Clipboard(text, preserving: before != nil) else { completion(.failed); return }
    guard let focus, focus.paste(ifCurrent: { clip.current }) else {
      completion(clip.current ? .copied : .failed)
      return
    }
    guard let before else { completion(.unverified); return }
    DispatchQueue.global(qos: .userInitiated).async {
      for _ in 0..<8 {
        Thread.sleep(forTimeInterval: 0.08)
        guard focus.matches() else { break }
        if let value = focus.value, value != before, value.contains(text) {
          DispatchQueue.main.async {
            clip.restore()
            completion(.written)
          }
          return
        }
      }
      DispatchQueue.main.async { completion(.unverified) }
    }
  }
}
