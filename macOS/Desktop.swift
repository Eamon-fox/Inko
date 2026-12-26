import AVFoundation
import Cocoa
import Carbon.HIToolbox
import SwiftUI

enum MenuBarIcon {
  // Fill the menu bar's 18-point artwork area, independent of the system symbol font.
  static func image(phase: Phase, ready: Bool, development: Bool) -> NSImage {
    let name: String?
    switch phase {
    case .listening: name = "record.circle.fill"
    case .busy: name = "ellipsis.circle"
    default: name = ready && development ? "hammer.circle" : nil
    }
    let size = NSSize(width: 18, height: 18)
    let symbol = name.flatMap { NSImage(systemSymbolName: $0, accessibilityDescription: nil) }
    let image = NSImage(size: size, flipped: true) { rect in
      NSColor.black.setFill()
      if let symbol {
        symbol.draw(in: rect)
      } else {
        // Match the app mark. Replace the short last bar with ! when setup needs attention.
        for (i, height) in [6, 12, 18, 9, 5].enumerated() {
          let x = CGFloat(i) * 4
          let h = CGFloat(height)
          if i == 4 && !ready {
            NSBezierPath(roundedRect: .init(x: x, y: 3, width: 2, height: 8),
                         xRadius: 1, yRadius: 1).fill()
            NSBezierPath(ovalIn: .init(x: x, y: 13, width: 2, height: 2)).fill()
          } else {
            NSBezierPath(roundedRect: .init(x: x, y: (18 - h) / 2, width: 2, height: h),
                         xRadius: 1, yRadius: 1).fill()
          }
        }
      }
      return true
    }
    image.isTemplate = true
    image.accessibilityDescription = AppProfile.current.title
    return image
  }
}

final class Keys {
  var tap: CFMachPort?
  var source: CFRunLoopSource?
  var pressed = false
  var chord = false
  var onToggle: () -> Void = {}
  var cancel: () -> Void = {}
  var onInput: () -> Void = {}
  var active = false
  var key: Int { UserDefaults.standard.bool(forKey: "rightOption") ? 61 : 63 }
  func uninstall() {
    if let source { CFRunLoopRemoveSource(CFRunLoopGetMain(), source, .commonModes) }
    if let tap { CFMachPortInvalidate(tap) }
    tap = nil
    source = nil
    pressed = false
    chord = false
  }
  func install() {
    if let tap = tap {
      CGEvent.tapEnable(tap: tap, enable: true)
      return
    }
    let mask: CGEventMask = [
      CGEventType.flagsChanged, .keyDown, .keyUp, .leftMouseDown, .rightMouseDown,
    ].reduce(0) { $0 | 1 << $1.rawValue }
    let callback: CGEventTapCallBack = { _, type, event, ptr in
      let me = Unmanaged<Keys>.fromOpaque(ptr!).takeUnretainedValue()
      if me.handle(type, event) { return nil }
      return Unmanaged.passUnretained(event)
    }
    guard
      let port = CGEvent.tapCreate(
        tap: .cgSessionEventTap, place: .headInsertEventTap, options: .defaultTap,
        eventsOfInterest: mask, callback: callback,
        userInfo: Unmanaged.passUnretained(self).toOpaque())
    else { return }
    tap = port
    source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, port, 0)
    CFRunLoopAddSource(CFRunLoopGetMain(), source, .commonModes)
    CGEvent.tapEnable(tap: port, enable: true)
  }
  func handle(_ type: CGEventType, _ event: CGEvent) -> Bool {
    if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
      pressed = false
      if let tap = tap { CGEvent.tapEnable(tap: tap, enable: true) }
      return false
    }
    if active && (type == .keyDown || type == .leftMouseDown || type == .rightMouseDown) {
      onInput()
    }
    let k = Int(event.getIntegerValueField(.keyboardEventKeycode))
    if type == .keyDown && k == 53 && active {
      chord = true
      DispatchQueue.main.async { self.cancel() }
      return true
    }
    if type == .flagsChanged && k == key {
      let down = event.flags.contains(key == 63 ? .maskSecondaryFn : .maskAlternate)
      if down && !pressed {
        pressed = true
        let others: CGEventFlags =
          key == 63
          ? [.maskCommand, .maskControl, .maskAlternate, .maskShift]
          : [.maskCommand, .maskControl, .maskSecondaryFn, .maskShift]
        chord = !event.flags.intersection(others).isEmpty
      } else if !down && pressed {
        pressed = false
        if !chord { DispatchQueue.main.async { self.onToggle() } }
      }
    } else if pressed && type != .keyUp {
      chord = true
    }
    return false
  }
}

struct Focus {
  let pid: pid_t
  let element: AXUIElement
  static func element(_ object: AXUIElement, _ key: String) -> CFTypeRef? {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(object, key as CFString, &value) == .success else {
      return nil
    }
    return value
  }
  // WeChat 4 exposes only its native window and menus, not its message editor.
  var windowOnly = false
  static func object(_ parent: AXUIElement, _ key: String) -> AXUIElement? {
    guard let v = element(parent, key), CFGetTypeID(v) == AXUIElementGetTypeID() else { return nil }
    return (v as! AXUIElement)
  }
  // Some desktop web editors expose a group with a writable text selection.
  // A selectable range alone also occurs in read-only documents.
  static func isEditor(role: String, editable: Bool?, writableSelection: @autoclosure () -> Bool) -> Bool {
    if let editable { return editable }
    if ["AXTextArea", "AXTextField", "AXComboBox", "AXSearchField"].contains(role) { return true }
    return role == "AXGroup" && writableSelection()
  }
  static func hasWritableSelection(_ item: AXUIElement) -> Bool {
    var writable: DarwinBoolean = false
    guard AXUIElementIsAttributeSettable(item, kAXSelectedTextAttribute as CFString, &writable) == .success,
      writable.boolValue, let raw = element(item, kAXSelectedTextRangeAttribute),
      CFGetTypeID(raw) == AXValueGetTypeID() else { return false }
    var range = CFRange()
    return AXValueGetValue(raw as! AXValue, .cfRange, &range) && range.location >= 0 && range.length >= 0
  }
  static func capture() -> Focus? {
    guard AXIsProcessTrusted(), !IsSecureEventInputEnabled(),
      let front = NSWorkspace.shared.frontmostApplication, front.processIdentifier != getpid()
    else { return nil }
    let pid = front.processIdentifier
    let app = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(app, 0.15)
    var item = object(app, kAXFocusedUIElementAttribute)
    if item == nil {
      let system = AXUIElementCreateSystemWide()
      AXUIElementSetMessagingTimeout(system, 0.15)
      var owner: pid_t = 0
      if let current = object(system, kAXFocusedUIElementAttribute),
        AXUIElementGetPid(current, &owner) == .success, owner == pid {
        item = current
      }
    }
    if let item {
      AXUIElementSetMessagingTimeout(item, 0.15)
      let role = element(item, kAXRoleAttribute) as? String ?? ""
      let editable = element(item, "AXEditable") as? Bool
      guard element(item, kAXSubroleAttribute) as? String != "AXSecureTextField",
        element(item, "AXProtectedContent") as? Bool != true,
        element(item, kAXEnabledAttribute) as? Bool != false,
        editable != false
      else { return nil }
      if isEditor(role: role, editable: editable, writableSelection: hasWritableSelection(item)) {
        return Focus(pid: pid, element: item)
      }
      guard role == "AXWindow" || role == "AXApplication" else { return nil }
    }
    guard front.bundleIdentifier == "com.tencent.xinWeChat",
      let window = object(app, kAXFocusedWindowAttribute),
      element(window, kAXSubroleAttribute) as? String == "AXStandardWindow",
      ["Weixin","WeChat","微信"].contains(element(window, kAXTitleAttribute) as? String ?? ""),
      element(window, "AXModal") as? Bool != true
    else { return nil }
    return Focus(pid: pid, element: window, windowOnly: true)
  }
  func matches() -> Bool {
    guard let now = Self.capture() else { return false }
    return pid == now.pid && windowOnly == now.windowOnly && CFEqual(element, now.element)
  }
  func canPasteInWeChat() -> Bool {
    func children(_ e: AXUIElement) -> [AXUIElement] {
      Self.element(e, kAXChildrenAttribute) as? [AXUIElement] ?? []
    }
    let app = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(app, 0.15)
    guard let bar = Self.object(app, kAXMenuBarAttribute) else { return false }
    for menu in children(bar) {
      for list in children(menu) {
        for entry in children(list) where
          (Self.element(entry, "AXMenuItemCmdChar") as? String)?.uppercased() == "V" &&
          Self.element(entry, "AXMenuItemCmdModifiers") as? Int == 0 {
          return Self.element(entry, kAXEnabledAttribute) as? Bool == true
        }
      }
    }
    return false
  }
  var value: String? {
    guard !windowOnly else { return nil }
    if let value = Self.element(element, kAXValueAttribute) as? String { return value }
    // A missing AXValue alone does not mean the field was empty.
    guard let count = Self.element(element, kAXNumberOfCharactersAttribute) as? Int,
      (0...4096).contains(count) else { return nil }
    return count == 0 ? "" : rangeText(CFRange(location: 0, length: count))
  }
  func paste(ifCurrent: () -> Bool) -> Bool {
    guard !windowOnly || canPasteInWeChat(),
      let src = CGEventSource(stateID: .privateState),
      let down = CGEvent(keyboardEventSource: src, virtualKey: 9, keyDown: true),
      let up = CGEvent(keyboardEventSource: src, virtualKey: 9, keyDown: false),
      matches(), CGEventSource.flagsState(.combinedSessionState).intersection([
        .maskCommand, .maskShift, .maskControl, .maskAlternate
      ]).isEmpty, ifCurrent(), NSWorkspace.shared.frontmostApplication?.processIdentifier == pid
    else { return false }
    down.flags = .maskCommand
    up.flags = .maskCommand
    down.postToPid(pid)
    up.postToPid(pid)
    return true
  }
}

enum Phase { case idle, listening, busy, success, canceled, notice }
struct Pill: View {
  let phase: Phase
  let levels: [Double]
  let note: String
  var copyAction: (() -> Void)? = nil
  var body: some View {
    Group {
      switch phase {
      case .listening:
        HStack(spacing: 7) {
          Circle().fill(Color(red: 1, green: 0.42, blue: 0.34)).frame(width: 6, height: 6).shadow(
            color: .red.opacity(0.6), radius: 3)
          HStack(spacing: 1.7) {
            ForEach(0..<15, id: \.self) { i in
              let taper = 1 - 0.76 * pow(Double(abs(i - 7)) / 7, 1.7)
              Capsule().fill(.white.opacity(0.52 + 0.46 * taper))
                .frame(width: 2.1, height: 2.2 + 14 * levels[i] * taper * (i % 2 == 0 ? 0.72 : 1))
            }
          }
        }.frame(width: 84)
      case .busy:
        TimelineView(.animation(minimumInterval: 0.03)) { ctx in
          HStack(spacing: 4) {
            ForEach(0..<3, id: \.self) { i in
              let t = ctx.date.timeIntervalSinceReferenceDate - Double(i) * 0.09
              let v = pow(max(0, sin(t * 7.7)), 2)
              Circle().fill(.white.opacity(0.5 + 0.5 * v)).frame(width: 4, height: 4).offset(
                y: 1 - v * 3.5)
            }
          }
        }.frame(width: 46)
      case .success, .canceled:
        Image(systemName: phase == .success ? "checkmark" : "xmark")
          .font(.system(size: 12, weight: .bold)).foregroundStyle(
            phase == .success ? Color.mint : Color.white
          ).frame(width: 32)
      case .notice:
        if let copyAction {
          Button(action: copyAction) {
            Label("复制失败 · 点此重试", systemImage: "doc.on.doc")
              .foregroundStyle(.white).padding(.horizontal, 16)
          }.buttonStyle(.plain)
        } else {
        Text(note).lineLimit(1).font(.system(size: 12, weight: .medium)).foregroundStyle(.white)
          .padding(.horizontal, 14)
        }
      default: EmptyView()
      }
    }
    .frame(height: 28)
    .background(
      LinearGradient(
        colors: [Color(white: 0.18), Color(white: 0.095)], startPoint: .top, endPoint: .bottom),
      in: Capsule()
    )
    .overlay(Capsule().strokeBorder(.white.opacity(0.18), lineWidth: 0.7))
    .shadow(color: .black.opacity(0.22), radius: 4, y: 2)
    .animation(.easeOut(duration: 0.105), value: levels)
    .animation(.easeOut(duration: 0.125), value: phase)
    .frame(width: 300, height: 48)
  }
}
final class Overlay {
  let panel = NSPanel(
    contentRect: NSRect(x: 0, y: 0, width: 300, height: 48),
    styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: false)
  var levels = Array(repeating: 0.0, count: 15)
  let host = NSHostingView(rootView: Pill(phase: .idle, levels: [], note: ""))
  var timer: Timer?
  init() {
    panel.isOpaque = false
    panel.backgroundColor = .clear
    panel.ignoresMouseEvents = true
    panel.hidesOnDeactivate = false
    panel.level = .statusBar
    panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
    panel.hasShadow = false
    panel.contentView = host
  }
  func show(_ phase: Phase, _ note: String = "", level: Double = 0, copyAction: (() -> Void)? = nil) {
    timer?.invalidate()
    if phase == .listening {
      levels = Array(levels[1...7]) + [level] + Array(levels[7...13])
    } else {
      levels = Array(repeating: 0, count: 15)
    }
    panel.ignoresMouseEvents = copyAction == nil
    host.rootView = Pill(phase: phase, levels: levels, note: note, copyAction: copyAction)
    if !panel.isVisible {
      let screen =
        NSScreen.screens.first { $0.frame.contains(NSEvent.mouseLocation) } ?? NSScreen.main
      if let b = screen?.visibleFrame {
        panel.setFrameOrigin(NSPoint(x: b.midX - 150, y: b.minY + 14))
      }
      panel.orderFrontRegardless()
    }
    if [.success, .canceled, .notice].contains(phase) {
      timer = Timer.scheduledTimer(withTimeInterval: copyAction != nil ? 8 : (phase == .notice ? 2.4 : 0.39), repeats: false)
      { [weak self] _ in self?.panel.orderOut(nil); self?.host.rootView.copyAction = nil }
    }
  }
}
