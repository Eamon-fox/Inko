import Cocoa
import SwiftUI

struct CorrectionTrace {
  static let punctuation = CharacterSet(charactersIn: " \t\n，,。！!？?；;：:、\"“”‘’()（）")
  static func clean(_ s: String) -> String {
    s.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n")
      .replacingOccurrences(of: "\u{200b}", with: "").trimmingCharacters(in: .whitespacesAndNewlines)
  }
  static func replacement(_ original: String, _ edited: String, _ lex: Lexicon) -> String? {
    let before = original.trimmingCharacters(in: punctuation)
    let after = edited.trimmingCharacters(in: punctuation)
    let a = Array(before), b = Array(after)
    guard !a.isEmpty, !b.isEmpty, a != b, b.count*5 >= a.count, abs(a.count-b.count) <= 32 else { return nil }
    func token(_ c: Character) -> Bool { c.isASCII && (c.isLetter || c.isNumber || "_+#.-".contains(c)) }
    var start = 0, i = a.count, j = b.count
    while start < min(i,j) && a[start] == b[start] { start += 1 }
    while i > start && j > start && a[i-1] == b[j-1] { i -= 1; j -= 1 }
    guard i-start <= 36, j-start <= 36 else { return nil }
    let trimSuffix = j == start && (start == b.count || !token(b[start]))
    if j == start {
      guard start > 0, token(b[start-1]),
        !trimSuffix || (i-start <= 3 && a[start..<i].allSatisfy(token)) else { return nil }
      start -= 1
    }
    if start == a.count || after.contains(before) {
      guard start > 0, start < b.count, token(a[start-1]), token(b[start]) else { return nil }
      if start == a.count && (j-start > 3 || (original == before && lex.match(String(b.suffix(32))).isEmpty)) { return nil }
    }
    if a[start..<i].allSatisfy({ $0.isWhitespace }) &&
        !(start > 0 && start < b.count && token(a[start-1]) && token(b[start])) { return nil }
    while start > 0 && start < b.count && token(b[start-1]) && token(b[start]) { start -= 1 }
    while j < b.count && j > 0 && token(b[j-1]) && token(b[j]) { j += 1; i += 1 }
    let trim = punctuation.union(CharacterSet(charactersIn: "."))
    let old = String(a[start..<i]).trimmingCharacters(in: trim)
    let word = String(b[start..<j]).trimmingCharacters(in: trim)
    guard !old.isEmpty, old != word, Lexicon.accepts(word),
      !word.hasPrefix(old + " "), old.count <= max(12,word.count*2), old.split(separator:" ").count <= 3,
      !old.contains(where: { "\n，。！？；".contains($0) }),
      !(start > 0 && "@/\\:=#".contains(b[start-1])), !(j < b.count && "@/\\=".contains(b[j])),
      word.range(of: #"(?i)sk[-_]|gh[pousr]_|github_pat_|akia|bearer\b|eyJ|[0-9a-f]{16,}|\d{7,}"#, options:.regularExpression) == nil
    else { return nil }
    let key = word.lowercased()
    if old.lowercased() == key || trimSuffix {
      guard lex.index[key] == word, !Lexicon.unitKeys.contains(key) else { return nil }
      return word
    }
    let delta = word.difference(from: old)
    guard delta.removals.count*2 <= a.count, delta.count <= 2*a.count else { return nil }
    if let existing = lex.index[key] {
      return existing == word ? existing : nil
    }
    guard word.count <= 24, old.count <= 18, !before.contains(word),
      !(word.hasPrefix(old) && edited.hasPrefix(original)),
      word.range(of: #"^[a-zA-Z][a-zA-Z0-9_.+#-]*(?: [a-zA-Z0-9_.+#-]+){0,2}$"#, options:.regularExpression) != nil,
      word.range(of: "[A-Z0-9_.+#-]", options:.regularExpression) != nil ||
      (word.count >= 4 && old.range(of: "[一-鿿]", options:.regularExpression) != nil)
    else { return nil }
    return word
  }
  var removed: Set<String> {
    guard term != nil else { return [] }
    return Set(lex.match(text)).subtracting(lex.match(previous))
  }
  let text: String
  let lex: Lexicon
  let initial: Double
  var deadline: Double
  var changed: Double
  var anchor: (String,String)?
  var previous: String
  var term: String?
  init(_ value: String, _ lex: Lexicon, _ now: Double) {
    text = Self.clean(value)
    previous = text
    self.lex = lex
    initial = now
    deadline = now + 15
    changed = now
  }
  mutating func sample(_ input: String, _ now: Double, enter: Bool = false) -> Bool {
    let value = Self.clean(input)
    guard !text.isEmpty, value.count <= 4096 else { term = nil; return false }
    guard let (left,right) = anchor else {
      let parts = value.components(separatedBy: text)
      if parts.count == 1 { return now - initial < 1.3 }
      guard parts.count == 2 else { return false }
      anchor = (parts[0],parts[1])
      return true
    }
    if value.isEmpty {
      if !enter { term = nil }
      return false
    }
    guard value.hasPrefix(left), value.hasSuffix(right), value.count >= left.count+right.count else {
      term = nil
      return false
    }
    let part = String(value.dropFirst(left.count).dropLast(right.count))
    if part != previous {
      if term != nil && part.hasPrefix(previous), let c = part.dropFirst(previous.count).unicodeScalars.first,
          Self.punctuation.contains(c) { return true }
      previous = part
      changed = now
      term = Self.replacement(text,part,lex)
      if term != nil { deadline = now + 15 }
    }
    return true
  }
}

extension Focus {
  func rangeText(_ range: CFRange) -> String? {
    var r = range
    var out: CFTypeRef?
    guard let value = AXValueCreate(.cfRange, &r),
      AXUIElementCopyParameterizedAttributeValue(element, kAXStringForRangeParameterizedAttribute as CFString, value, &out) == .success
    else { return nil }
    return out as? String
  }
  func field() -> String? {
    guard matches(), let count = Self.element(element, kAXNumberOfCharactersAttribute) as? Int,
          (0...4096).contains(count) else { return nil }
    let value = rangeText(CFRange(location: 0, length: count)) ?? (Self.element(element,kAXValueAttribute) as? String)
    guard let value, value.utf16.count <= 4096, matches() else { return nil }
    return value
  }
  func context() -> (String,String)? {
    guard matches() else { return nil }
    let app = NSRunningApplication(processIdentifier: pid)?.localizedName ?? ""
    var title = app, labels = [String]()
    if let window = Self.element(element,kAXWindowAttribute), CFGetTypeID(window) == AXUIElementGetTypeID() {
      let win = window as! AXUIElement
      title += " " + String((Self.element(win,kAXTitleAttribute) as? String ?? "").prefix(250))
      var point = CGPoint.zero
      if let p = Self.element(element,kAXPositionAttribute), CFGetTypeID(p) == AXValueGetTypeID(),
         AXValueGetValue(p as! AXValue,.cgPoint,&point) {
        let owner = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(owner,0.06)
        for offset: CGFloat in [55,160,300,480] {
          var node: AXUIElement?
          guard AXUIElementCopyElementAtPosition(owner,Float(point.x+80),Float(point.y-offset),&node) == .success,
            let item = node, (Self.element(item,kAXRoleAttribute) as? String) == "AXStaticText",
            let parent = Self.element(item,kAXWindowAttribute), CFEqual(parent,win),
            let s = Self.element(item,kAXValueAttribute) as? String else { continue }
          labels.append(String(s.suffix(240)))
        }
      }
    }
    var r = CFRange(location:0,length:0)
    if let raw = Self.element(element,kAXSelectedTextRangeAttribute), CFGetTypeID(raw) == AXValueGetTypeID(),
       AXValueGetValue(raw as! AXValue,.cfRange,&r), r.location > 0 {
      let n = min(1200,r.location)
      if let s = rangeText(CFRange(location:r.location-n,length:n)) { labels.append(s) }
    }
    return matches() ? (title, labels.joined(separator:"\n")) : nil
  }
}

final class EditWatch {
  private var timer: Timer?
  private var generation = UUID()
  private var reading = false
  private var trace: CorrectionTrace?
  private var lastEnter = -100.0
  private var due = 0.0
  private var periodic = 0.0
  private var now: Double { ProcessInfo.processInfo.systemUptime }
  func cancel() {
    timer?.invalidate()
    timer = nil
    trace = nil
    generation = UUID()
    reading = false
  }
  func finish(_ stable: Double = 0.5) -> (String, Set<String>)? {
    defer { cancel() }
    guard let tr = trace, now-tr.changed >= stable || now-lastEnter < 0.8 else { return nil }
    return tr.term.map { ($0, tr.removed) }
  }
  func start(_ focus: Focus, text: String, lex: Lexicon, notify: @escaping ((String, Set<String>)) -> Void) {
    cancel()
    guard !text.isEmpty, text.utf16.count <= 4096 else { return }
    let id = generation
    trace = CorrectionTrace(text,lex,now)
    lastEnter = -100
    periodic = now+0.065
    due = .infinity
    timer = Timer.scheduledTimer(withTimeInterval:0.05,repeats:true) { [weak self] _ in
      guard let self, let t = self.trace else { return }
      let at = self.now
      if CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType:.keyDown) < 0.06 {
        self.due = at+0.10
      }
      if CGEventSource.keyState(.combinedSessionState,key:36) || CGEventSource.keyState(.combinedSessionState,key:76) {
        self.lastEnter = at
        self.due = at
      }
      guard !self.reading, at >= min(self.periodic,self.due,t.deadline) else { return }
      self.reading = true
      self.due = .infinity
      DispatchQueue.global(qos:.utility).async {
        let sample = focus.field()
        DispatchQueue.main.async {
          guard self.generation == id else { return }
          self.reading = false
          let stamp = self.now
          if let sample, self.trace?.sample(sample, stamp, enter:stamp-self.lastEnter < 0.8) == true,
             let current = self.trace, stamp < current.deadline {
            self.periodic = stamp + (current.anchor == nil ? 0.14 : 1)
          } else if let term = self.finish(0.25) { notify(term) }
        }
      }
    }
  }
}

final class WordPrompt {
  private let panel = NSPanel(contentRect: NSRect(x:0,y:0,width:342,height:48),
     styleMask:[.nonactivatingPanel,.borderless],backing:.buffered,defer:false)
  private var timer: Timer?
  func hide() { timer?.invalidate(); panel.orderOut(nil); panel.contentView = nil }
  func show(_ word:String, decide:@escaping (Bool)->Void) {
    hide()
    let content = HStack(spacing:12) {
      Text(word).lineLimit(1).truncationMode(.middle).font(.system(size:14,weight:.medium))
      Spacer(minLength:0)
      Button("加入词典") { decide(true) }.buttonStyle(.borderedProminent).tint(.orange)
      Button("忽略") { decide(false) }.buttonStyle(.plain).foregroundStyle(.secondary)
    }.padding(.horizontal,14).frame(width:342,height:48).background(.regularMaterial,in:Capsule())
    panel.contentView = NSHostingView(rootView:content)
    panel.isOpaque = false
    panel.backgroundColor = .clear
    panel.level = .statusBar
    panel.collectionBehavior = [.canJoinAllSpaces,.fullScreenAuxiliary,.ignoresCycle]
    if let f = (NSScreen.screens.first { $0.frame.contains(NSEvent.mouseLocation) } ?? NSScreen.main)?.visibleFrame {
      panel.setFrameOrigin(NSPoint(x:f.midX-171,y:f.minY+58))
    }
    panel.orderFrontRegardless()
    timer = Timer.scheduledTimer(withTimeInterval:9,repeats:false) { [weak self] _ in self?.hide() }
  }
}
