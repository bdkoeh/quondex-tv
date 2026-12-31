import SwiftUI
import UIKit
import AVFoundation

@main
struct QuondexTVApp: App {
    @StateObject private var model = TVModel()

    init() {
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        try? AVAudioSession.sharedInstance().setActive(true)
    }

    var body: some Scene {
        WindowGroup {
            Group {
                switch model.phase {
                case .signedOut:
                    LoginView(model: model)
                case .loading(let message):
                    NoticeScreen(title: "QUONDEX TV", message: message)
                case .failed(let message):
                    NoticeScreen(title: "PLEASE STAND BY", message: message, retry: { model.start() })
                case .ready:
                    TVScreen(model: model)
                }
            }
            .preferredColorScheme(.dark)
            .onAppear { model.start() }
            .onReceive(NotificationCenter.default.publisher(for: UIApplication.willResignActiveNotification)) { _ in
                model.reportViewing(why: "close")
            }
            .onReceive(NotificationCenter.default.publisher(for: UIApplication.didBecomeActiveNotification)) { _ in
                model.refresh()
            }
        }
    }
}

struct NoticeScreen: View {
    var title: String
    var message: String
    var retry: (() -> Void)?

    var body: some View {
        ZStack {
            Backdrop()
            VStack(spacing: 34) {
                Deck(title, size: 110)
                Deck(message, size: 32).opacity(0.9).frame(maxWidth: 1400)
                if let retry { Button("Try Again", action: retry) }
            }
            VStack {
                HStack { Deck("PLAY \u{25B6}", size: 44); Spacer(); Deck("SP", size: 44) }
                Spacer()
                HStack {
                    Spacer()
                    Deck(ChannelBanner.stamp.string(from: Date()), size: 38).foregroundStyle(Theme.stamp)
                }
            }
            .padding(.horizontal, 100).padding(.vertical, 60)
        }
        .ignoresSafeArea()
    }
}

/// Quondex, dark and out of focus: the background behind the guide and the start-up screens.
/// The picture is blurred and darkened ahead of time (tools/make-backdrop.sh), so drawing it costs nothing.
struct Backdrop: View {
    var body: some View {
        GeometryReader { geo in
            Image("GuideBackdropSoft").resizable().scaledToFill()
                .frame(width: geo.size.width, height: geo.size.height).clipped()
        }
        .ignoresSafeArea()
    }
}

enum Theme {
    static let gold = Color(red: 1.0, green: 0.82, blue: 0.2)
    static let navy = Color(red: 0.03, green: 0.07, blue: 0.25)
    static let cell = Color(red: 0.09, green: 0.19, blue: 0.52)
    static let stamp = Color(red: 1.0, green: 0.69, blue: 0.13)
    static let cellNow = Color(red: 0.13, green: 0.29, blue: 0.68)
    static let guideBackground = LinearGradient(
        colors: [Color(red: 0.02, green: 0.05, blue: 0.22), Color(red: 0.05, green: 0.13, blue: 0.40)],
        startPoint: .top, endPoint: .bottom)
}

extension Color {
    init(hex: String?, fallback: Color = Theme.cell) {
        guard let hex, let value = UInt32(hex.replacingOccurrences(of: "#", with: ""), radix: 16) else {
            self = fallback; return
        }
        self = Color(red: Double((value >> 16) & 0xFF) / 255, green: Double((value >> 8) & 0xFF) / 255,
                     blue: Double(value & 0xFF) / 255)
    }
}

enum Clock {
    static let time: DateFormatter = {
        let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "h:mm"; return f
    }()
    static let timeAMPM: DateFormatter = {
        let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "h:mm a"; return f
    }()
    static let day: DateFormatter = {
        let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "EEE M/d"; return f
    }()
}
