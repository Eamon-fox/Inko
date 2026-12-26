import Foundation
import CryptoKit

// All matching happens locally. A snapshot can only hold existing dictionary spellings.
struct Lexicon {
  static let unitKeys = Set("mm nm pm um μm µm cm ml μl µl ul nl mg ng pg μg µg ug mv mw ms min".split(separator: " ").map(String.init))
  let index: [String: String]
  let profiles: [(NSRegularExpression, [String])]
  private let prefixes: Set<String>
  static func accepts(_ w: String) -> Bool {
    w.range(of: #"^[\w .+#'-]{2,32}\z"#, options: .regularExpression) != nil &&
      !w.allSatisfy(\.isNumber)
  }
  init(_ words: [String]) {
    var valid = [String: String]()
    var starts = Set<String>()
    var ordered = [String]()
    for word in words where Self.accepts(word) && valid[word.lowercased()] == nil {
      let key = word.lowercased()
      valid[key] = word
      ordered.append(word)
      for n in 1...key.count { starts.insert(String(key.prefix(n))) }
    }
    index = valid
    prefixes = starts
    let rules = [
      (#"(?i)\b(codex|pycharm|code|terminal|iterm2?|powershell|github|git|python|vscode|xcode)\b|代码|开发|编程"#,
       #"(?i)\.\w{1,6}$|\b(api|git\w*|python|codex|cli|sql|timeout|json|node|docker|readme)\b|[_/]|tool call"#),
      (#"(?i)\b(pubmed|zotero|biorxiv|igv|genome|protein|rna|dna|seq)\b|论文|基因|生物|测序|实验"#,
       #"(?i:rna|dna|gene|seq|protein|splice|splicing|buffer)|[A-Z]{3,}\d{1,3}"#),
      (#"(?i)\b(powerpnt|powerpoint|winword|word|excel|wps|keynote|office)\b|幻灯片|演示文稿"#,
       #"(?i)docx?|pptx?|pdf|xlsx?|slides?|word|office|keynote"#),
      (#"(?i)\b(chatgpt|claude|gemini|copilot|codex|ollama)\b|大模型|人工智能"#,
       #"(?i)gpt|llm|claude|gemini|deepseek|qwen|ollama|agent|codex|anthropic"#)
    ]
    profiles = rules.map { trigger, pattern in
      let re = try! NSRegularExpression(pattern: pattern)
      let matches = ordered.filter { re.firstMatch(in: $0, range: NSRange(location: 0, length: $0.utf16.count)) != nil }
      return (try! NSRegularExpression(pattern: trigger), Array(matches.prefix(48)))
    }
  }
  func match(_ text: String) -> [String] {
    let s = Array(text.suffix(2800))
    func latin(_ c: Character) -> Bool { c.isASCII && (c.isLetter || c.isNumber || c == "_") }
    var found = [String: Int]()
    var end = 0
    for i in s.indices where i >= end {
      let joined = i > 0 && latin(s[i]) && latin(s[i-1])
      if joined && !s[i-1].isNumber { continue }
      var key = ""
      var best: String?
      for j in i..<min(i+36,s.count) {
        key += s[j].lowercased()
        if !prefixes.contains(key) { break }
        guard let word = index[key],
          !(latin(s[j]) && j+1 < s.count && latin(s[j+1])) else { continue }
        let unit = Self.unitKeys.contains(key)
        if joined && !unit || unit && String(s[i...j]) != word { continue }
        best = word
        end = j + 1
      }
      if let best { found[best] = i }
    }
    return found.sorted { $0.value > $1.value }.prefix(64).map(\.key)
  }
  func scene(_ title: String) -> [String] {
    let heading = String(title.prefix(350))
    var seen = Set<String>()
    return profiles.flatMap { re, words -> [String] in
      guard re.firstMatch(in: heading, range: NSRange(heading.startIndex..., in: heading)) != nil
        else { return [] }
      return words.filter { seen.insert($0).inserted }
    }
  }
}

// Only dictionary entries survive the asynchronous window read.
struct RecentContext {
  let time: Date
  let words: [String]
  let scene: [String]
  init(_ lex: Lexicon, title: String, body: String, time: Date = Date()) {
    self.time = time
    words = lex.match(title + "\n" + body)
    scene = lex.scene(title)
  }
}

struct Ranking {
  let lex: Lexicon
  var counts = [String: Int]()
  var last = [String: Date]()
  var edits: [String: Date]
  let preferred: [String]
  let starter: [String]
  // A correction invalidates the previous hint, not the spelling itself.
  var superseded = [String: Date]()
  mutating func suppress(_ removed: Set<String>, now: Date = Date()) {
    superseded = superseded.filter { $0.value > now }
    for word in removed { superseded[word] = now.addingTimeInterval(1800) }
  }
  static let day: TimeInterval = 86400
  init(_ words: [String], _ history: [Entry], _ boosts: [String: Date], _ preferred: [String], now: Date = Date()) {
    let dict = Lexicon(words)
    self.lex = dict
    starter = Local.starter.filter { dict.index[$0.lowercased()] == $0 }
    self.preferred = preferred.filter { dict.index[$0.lowercased()] == $0 }
    edits = boosts.filter { dict.index[$0.key.lowercased()] == $0.key && (0..<7*Self.day).contains(now.timeIntervalSince($0.value)) }
    for e in history.prefix(2500) where e.note == "已输入" && now.timeIntervalSince(e.date) < 30*Self.day {
      observe(e.text, e.date)
    }
    for (w,t) in edits { record(w,t) }
  }
  mutating func record(_ w: String, _ date: Date) {
    superseded.removeValue(forKey: w)
    counts[w, default: 0] += 1
    last[w] = max(last[w] ?? date, date)
  }
  mutating func observe(_ text: String, _ date: Date) {
    for w in lex.match(text) { record(w, date) }
  }
  func select(_ title: String = "", _ visible: String = "", now: Date = Date()) -> [String: Int] {
    select(context: title.isEmpty && visible.isEmpty ? [] :
      [RecentContext(lex, title: title, body: visible, time: now)], now: now)
  }
  func select(context: [RecentContext], now: Date = Date()) -> [String: Int] {
    func allowed(_ w: String) -> Bool { (superseded[w] ?? .distantPast) <= now }
    func age(_ w: String) -> Double { max(0, now.timeIntervalSince(last[w] ?? .distantPast)) }
    func confirmed(_ w: String) -> Bool { now.timeIntervalSince(edits[w] ?? .distantPast) < 7*Self.day }
    func score(_ w: String) -> Double {
      log2(1 + Double(counts[w] ?? 0)) / (1 + age(w)/(5*Self.day)) + (confirmed(w) ? 2 : 0)
    }
    let ranked = counts.keys.compactMap { w -> (String, Double, Double)? in
      let elapsed = age(w)
      guard elapsed < 30*Self.day, allowed(w) else { return nil }
      return (w, score(w), elapsed)
    }.sorted { a,b in
      if a.1 != b.1 { return a.1 > b.1 }
      return a.2 != b.2 ? a.2 < b.2 : a.0 < b.0
    }.prefix(48).map(\.0)
    let valid = context.reversed().filter { now.timeIntervalSince($0.time) < 1800 }
    var scene = valid.first?.scene ?? []
    if !scene.isEmpty {
      let order = Dictionary(uniqueKeysWithValues: ranked.enumerated().map { ($1, $0) })
      scene.sort { order[$0, default: 99] < order[$1, default: 99] }
    }
    var result = [String:Int]()
    var left = 200
    func take<S: Sequence>(_ words: S, _ weight: Int) where S.Element == String {
      for w in words where allowed(w) && result[w] == nil && result.count < 30 && w.utf8.count + 3 <= left {
        result[w] = weight
        left -= w.utf8.count + 3
      }
    }
    take(ranked.filter(confirmed).prefix(6), 4)
    for item in valid { take(item.words, 4) }
    take(ranked.filter { age($0) < 1800 }.prefix(10), 3)
    take(scene.prefix(12), 2)
    take(ranked.prefix(22), 2)
    take(preferred.prefix(22), 2)
    if result.isEmpty { take(starter.prefix(6), 2) }
    return result
  }
}

struct HintSnapshot: Sendable {
  let terms: [String:Int]
  init(_ terms: [String:Int] = [:]) { self.terms = terms }
}

extension Local {
  static var boosts: URL { dir.appendingPathComponent("corrections.enc") }
  static func priorities() throws -> [String: Date] {
    guard FileManager.default.fileExists(atPath: boosts.path) else { return [:] }
    let box = try AES.GCM.SealedBox(combined: Data(contentsOf: boosts))
    return try JSONDecoder().decode([String:Date].self, from: AES.GCM.open(box, using: Vault.historyKey()))
  }
  static func storePriorities(_ items: [String:Date]) throws {
    let box = try AES.GCM.seal(JSONEncoder().encode(items), using: Vault.historyKey())
    guard let data = box.combined else { throw Issue("词条优先级加密失败") }
    try write(data, to: boosts)
  }
  static var preferred: [String] {
    guard let data = try? Data(contentsOf: dir.appendingPathComponent("preferred.json")) else { return [] }
    return (try? JSONDecoder().decode([String].self, from: data)) ?? []
  }
}
