import AppKit

// Coordinates in Finder points. dmgbuild combines the two resolutions into one TIFF.
let width = 744, height = 520
let ink = NSColor(srgbRed: 0.15, green: 0.15, blue: 0.14, alpha: 1)
let muted = NSColor(srgbRed: 0.36, green: 0.36, blue: 0.35, alpha: 1)
let accent = NSColor(srgbRed: 0.85, green: 0.30, blue: 0.16, alpha: 1)

func label(_ text: String, _ x: CGFloat, _ y: CGFloat, _ size: CGFloat,
           _ weight: NSFont.Weight = .regular, _ color: NSColor = ink) {
  let attrs: [NSAttributedString.Key: Any] = [
    .font: NSFont.systemFont(ofSize: size, weight: weight), .foregroundColor: color,
  ]
  let bounds = (text as NSString).size(withAttributes: attrs)
  precondition(x + bounds.width < CGFloat(width) - 24 && y + bounds.height < CGFloat(height))
  (text as NSString).draw(at: NSPoint(x: x, y: y), withAttributes: attrs)
}

func draw() {
  NSColor(white: 0.975, alpha: 1).setFill()
  NSRect(x: 0, y: 0, width: width, height: height).fill()
  label("把 Inko 拖到「应用程序」", 38, 26, 25, .bold)
  label("复制完成后，从「应用程序」打开 Inko。", 39, 65, 15, .regular, muted)
  // The app, Applications link and guide are actual Finder items.
  let arrow = NSBezierPath()
  arrow.move(to: .init(x: 202, y: 151))
  arrow.line(to: .init(x: 318, y: 151))
  arrow.move(to: .init(x: 305, y: 138))
  arrow.line(to: .init(x: 318, y: 151))
  arrow.line(to: .init(x: 305, y: 164))
  arrow.lineWidth = 4
  arrow.lineCapStyle = .round
  arrow.lineJoinStyle = .round
  accent.setStroke()
  arrow.stroke()
  NSColor(white: 0.86, alpha: 1).setFill()
  NSRect(x: 519, y: 113, width: 1, height: 104).fill()

  NSColor.white.setFill()
  NSBezierPath(roundedRect: .init(x: 22, y: 248, width: 700, height: 220),
               xRadius: 18, yRadius: 18).fill()
  label("首次打开时，如果看到 “Apple could not verify…”", 43, 267, 18, .semibold)
  let steps = [
    "点「完成」（Done）。确认来源可信后，再继续。",
    "打开「系统设置」→「隐私与安全性」（Privacy & Security）。",
    "向下找到 Inko，点「仍要打开」（Open Anyway），按提示确认。",
  ]
  for (index, text) in steps.enumerated() {
    let y = CGFloat(308 + index * 32)
    label(String(index + 1), 46, y, 16, .bold, accent)
    label(text, 70, y, 16)
  }
  label("没看到「仍要打开」？从「应用程序」再打开一次 Inko，然后回到系统设置查看。",
        43, 424, 14, .regular, muted)
}

for scale in [1, 2] {
  let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width * scale,
    pixelsHigh: height * scale, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
    isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
  bitmap.size = NSSize(width: width, height: height)
  let context = NSGraphicsContext(bitmapImageRep: bitmap)!
  NSGraphicsContext.current = NSGraphicsContext(cgContext: context.cgContext, flipped: true)
  context.cgContext.translateBy(x: 0, y: CGFloat(height))
  context.cgContext.scaleBy(x: 1, y: -1)
  draw()
  NSGraphicsContext.current = nil
  let file = scale == 1 ? "install.png" : "install@2x.png"
  try bitmap.representation(using: .png, properties: [:])!.write(to:
    URL(fileURLWithPath: CommandLine.arguments[1]).appendingPathComponent(file))
}
