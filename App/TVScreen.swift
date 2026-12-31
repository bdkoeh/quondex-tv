import SwiftUI
import CableCore

struct TVScreen: View {
    @ObservedObject var model: TVModel
    @FocusState private var remoteFocused: Bool

    var body: some View {
        GeometryReader { geo in
            let full = CGRect(origin: .zero, size: geo.size)
            ZStack(alignment: .topLeading) {
                Color.black

                picture
                    .frame(width: full.width, height: full.height)
                    .clipped()

                // Quondex, dark and out of focus, behind the guide. The channel keeps playing underneath (sound only).
                if model.guideOpen { Backdrop() }

                if model.guideOpen {
                    GuideView(model: model)
                } else {
                    remoteCatcher
                    if let note = model.captionNote, model.options == nil {
                        Deck(note, size: 32)
                            .padding(.horizontal, 26).padding(.vertical, 14)
                            .background(Color.black.opacity(0.7))
                            .overlay(Rectangle().stroke(Color.white.opacity(0.8), lineWidth: 2))
                            .offset(x: 100, y: 70)
                    }
                    if let options = model.options {
                        VStack(alignment: .leading, spacing: 0) {
                            Deck("MENU", size: 28)
                                .padding(.horizontal, 26).padding(.top, 20).padding(.bottom, 10)
                            ForEach(Array(options.enumerated()), id: \.element.id) { index, row in
                                if index == 1 {
                                    Deck("AUDIO", size: 22).opacity(0.7)
                                        .padding(.horizontal, 26).padding(.top, 14).padding(.bottom, 4)
                                }
                                HStack(spacing: 18) {
                                    Deck(row.audioIndex == nil ? row.label : (row.chosen ? "\u{25B6}" : " "), size: 30, glow: index != model.optionIndex)
                                    Deck(row.audioIndex == nil ? (row.chosen ? "On" : "Off") : row.label, size: 30, glow: index != model.optionIndex)
                                    Spacer(minLength: 0)
                                }
                                .foregroundStyle(index == model.optionIndex ? Color.black : .white)
                                .padding(.horizontal, 26).padding(.vertical, 12)
                                .background(index == model.optionIndex ? Color.white : Color.clear)
                            }
                        }
                        .padding(.bottom, 16)
                        .frame(width: 660, alignment: .leading)
                        .background(Color.black.opacity(0.7))
                        .overlay(Rectangle().stroke(Color.white.opacity(0.8), lineWidth: 2))
                        .offset(x: 100, y: 70)
                    }
                    if model.bannerVisible {
                        VStack { Spacer(); ChannelBanner(model: model) }
                            .transition(.move(edge: .bottom).combined(with: .opacity))
                    }
                }
            }
            .animation(.easeOut(duration: 0.2), value: model.bannerVisible)
        }
        .ignoresSafeArea()
        .onAppear { remoteFocused = true }
        .onChange(of: model.guideOpen) { _, open in if !open { remoteFocused = true } }
    }

    private var picture: some View {
        ZStack {
            PlayerSurface(controller: model.player)
            switch model.mode {
            case .show:
                if let dim = model.onAir?.episode.dim, dim > 0 { Color.black.opacity(min(dim, 0.9)).allowsHitTesting(false) }
            case .filler: if !model.fillerPicture { FillerCard(model: model) }
            case .trouble: TroubleCard()
            }
            if model.staticVisible { StaticView() }
        }
    }

    /// Invisible full-screen control: up and down change channel, select opens the guide, Play/Pause opens the captions and audio menu.
    private var remoteCatcher: some View {
        Button(action: { if model.options != nil { model.chooseOption() } else { model.guideOpen = true } }) { Color.clear }
            .buttonStyle(InvisibleButtonStyle())
            .focused($remoteFocused)
            .onMoveCommand { direction in
                if model.options != nil {
                    if direction == .up { model.moveOption(-1) } else if direction == .down { model.moveOption(1) }
                    return
                }
                switch direction {
                case .up: model.channelUp()
                case .down: model.channelDown()
                default: model.showBanner()
                }
            }
            .onPlayPauseCommand { model.toggleOptions() }
            .onExitCommand(perform: model.options == nil ? nil : { model.closeOptions() })
    }
}

extension Episode {
    /// "S4 E15 · Promises" for an episode, "Movie · 1986" for a movie.
    var detailLine: String {
        if file != nil { return title }
        if isMovie { return (year ?? 0) > 0 ? "Movie · \(String(year ?? 0))" : "Movie" }
        return "S\(season) E\(number) · \(title)"
    }
}

struct InvisibleButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.frame(maxWidth: .infinity, maxHeight: .infinity).contentShape(Rectangle())
    }
}

struct ChannelBanner: View {
    @ObservedObject var model: TVModel

    var body: some View {
        if let channel = model.channel {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Deck("CH \(String(format: "%02d", channel.number))  \(channel.name)", size: 44)
                    Spacer()
                    Deck("SP  \(Clock.timeAMPM.string(from: model.now))", size: 44)
                }
                if let program = model.onAir {
                    Deck("\(program.episode.series)  \(program.episode.detailLine)", size: 36).minimumScaleFactor(0.6)
                    HStack(spacing: 18) {
                        Deck(Clock.time.string(from: program.start), size: 30)
                        GeometryReader { bar in
                            ZStack(alignment: .leading) {
                                Rectangle().stroke(Color.white.opacity(0.8), lineWidth: 2)
                                Rectangle().fill(Color.white).frame(width: bar.size.width * progress(program))
                            }
                        }
                        .frame(width: 460, height: 16)
                        Deck(Clock.time.string(from: program.slotEnd), size: 30)
                        Spacer()
                        Deck(ChannelBanner.stamp.string(from: model.now), size: 34)
                            .foregroundStyle(Theme.stamp)
                    }
                } else {
                    Deck("Off the air", size: 36)
                }
            }
            .padding(.horizontal, 40).padding(.vertical, 26)
            .background(Color.black.opacity(0.66))
            .overlay(Rectangle().stroke(Color.white.opacity(0.75), lineWidth: 2))
            .padding(.horizontal, 60).padding(.bottom, 54)
        }
    }

    static let stamp: DateFormatter = {
        let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "MMM d yyyy"; return f
    }()

    private func progress(_ program: Program) -> Double {
        let total = program.slotEnd.timeIntervalSince(program.start)
        return min(1, max(0, model.now.timeIntervalSince(program.start) / max(1, total)))
    }
}

/// Shown between shows until commercials are added.
struct FillerCard: View {
    @ObservedObject var model: TVModel

    var body: some View {
        GeometryReader { geo in
            let scale = geo.size.width / 1920
            ZStack {
                LinearGradient(colors: [Color(hex: model.channel?.color), Theme.navy],
                               startPoint: .topLeading, endPoint: .bottomTrailing)
                VStack(spacing: 28 * scale) {
                    Text(model.channel?.name.uppercased() ?? "")
                        .font(.system(size: 130 * scale, weight: .heavy, design: .rounded))
                        .minimumScaleFactor(0.4).lineLimit(1)
                    if let tagline = model.channel?.tagline, !tagline.isEmpty {
                        Text(tagline).font(.system(size: 44 * scale, weight: .medium)).opacity(0.85)
                    }
                    Text("We'll be right back").font(.system(size: 52 * scale, weight: .semibold))
                        .padding(.top, 30 * scale)
                    if let next = model.upNext() {
                        Text("Up next at \(Clock.time.string(from: next.start)): \(next.episode.series)")
                            .font(.system(size: 44 * scale, weight: .bold)).foregroundStyle(Theme.gold)
                            .lineLimit(1).minimumScaleFactor(0.5)
                    }
                }
                .padding(60 * scale)
                .shadow(color: .black.opacity(0.5), radius: 6, y: 3)
            }
        }
    }
}

struct TroubleCard: View {
    var body: some View {
        GeometryReader { geo in
            let scale = geo.size.width / 1920
            ZStack {
                HStack(spacing: 0) {
                    ForEach([Color.white, .yellow, .cyan, .green, .purple, .red, .blue], id: \.self) { $0 }
                }
                .opacity(0.85)
                VStack(spacing: 20 * scale) {
                    Text("TECHNICAL DIFFICULTIES").font(.system(size: 90 * scale, weight: .heavy))
                    Text("Please stand by").font(.system(size: 50 * scale, weight: .semibold))
                }
                .padding(40 * scale).background(Color.black.opacity(0.8))
            }
        }
    }
}

/// A burst of snow when the channel changes.
struct StaticView: View {
    var body: some View {
        TimelineView(.animation) { timeline in
            Canvas { context, size in
                var seed = UInt64(timeline.date.timeIntervalSinceReferenceDate * 1000) | 1
                let cols = 96, rows = 54
                let w = size.width / CGFloat(cols), h = size.height / CGFloat(rows)
                for row in 0..<rows {
                    for col in 0..<cols {
                        seed = seed &* 6364136223846793005 &+ 1442695040888963407
                        let gray = Double((seed >> 33) & 0xFF) / 255
                        context.fill(Path(CGRect(x: CGFloat(col) * w, y: CGFloat(row) * h, width: w + 1, height: h + 1)),
                                     with: .color(white: gray))
                    }
                }
            }
        }
        .background(Color.black)
    }
}

/// Tape-deck lettering, as on a camcorder's on-screen display: capitals, even spacing, a faint glow.
struct Deck: View {
    var text: String
    var size: CGFloat
    var glow: Bool
    init(_ text: String, size: CGFloat = 38, glow: Bool = true) { self.text = text; self.size = size; self.glow = glow }
    var body: some View {
        Text(text.uppercased())
            .font(.system(size: size, weight: .medium, design: .monospaced))
            .tracking(2).lineLimit(1)
            .shadow(color: .white.opacity(glow ? 0.45 : 0), radius: 5)
            .shadow(color: .black.opacity(glow ? 0.8 : 0), radius: 2)
    }
}
