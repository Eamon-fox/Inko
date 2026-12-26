import AppKit
import SwiftUI

@main
struct Preview {
  static func export(_ content: NSView, _ size: NSSize, _ file: String) throws {
    let window = NSWindow(
      contentRect: NSRect(origin: .zero, size: size), styleMask: [.borderless], backing: .buffered,
      defer: false)
    window.contentView = content
    window.setContentSize(size)
    content.frame = NSRect(origin: .zero, size: size)
    content.layoutSubtreeIfNeeded()
    window.displayIfNeeded()
    RunLoop.main.run(until: Date().addingTimeInterval(0.18))
    guard let b = content.bitmapImageRepForCachingDisplay(in: content.bounds) else {
      throw Issue("render failed")
    }
    content.cacheDisplay(in: content.bounds, to: b)
    let dest = URL(fileURLWithPath: FileManager.default.currentDirectoryPath).appendingPathComponent(
      "build/\(file).png")
    try b.representation(using: .png, properties: [:])!.write(to: dest)
  }
  @MainActor static func main() throws {
    let a = NSApplication.shared
    a.setActivationPolicy(.prohibited)
    a.appearance = NSAppearance(named: .aqua)
    let desk = Desk()
    desk.words = try Local.words()
    desk.hasKey = true
    desk.message = "请在设置中完成授权"
    for i in [3, 0] {
      desk.page = i
      let content = NSHostingView(
        rootView: Home(d: desk).background(Color(nsColor: .windowBackgroundColor)))
      try export(content, NSSize(width: 784, height: 522), "preview\(i)")
    }
    let levels = [0.08, 0.21, 0.18, 0.4, 0.5, 0.8, 0.7, 0.98, 0.7, 0.8, 0.5, 0.4, 0.18, 0.21, 0.08]
    let p = NSHostingView(
      rootView: Pill(phase: .listening, levels: levels, note: "").background(
        Color(nsColor: .windowBackgroundColor)))
    try export(p, NSSize(width: 300, height: 48), "pill")
    print("rendered")
  }
}
