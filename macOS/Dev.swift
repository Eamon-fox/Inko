import SwiftUI

// Separate executable and preferences domain. Never install Desk as the app delegate.
@main
struct VoiceInkPreview: App {
  @StateObject private var desk = Desk()

  var body: some Scene {
    Window("声笺 · 开发预览", id: "preview") {
      Home(d: desk, isPreview: true)
        .onAppear {
          desk.page = 3
          desk.message = "开发预览 · 设置独立保存，不录音、不连接百炼。"
        }
    }
    .defaultSize(width: 784, height: 522)
  }
}
