import SwiftUI
import CableCore

/// The channel grid, drawn like a camcorder's on-screen display over the dimmed, out-of-focus picture.
struct GuideView: View {
    @ObservedObject var model: TVModel
    @FocusState private var focused: String?

    private let channelColumn: CGFloat = 400
    private let rowHeight: CGFloat = 70
    private let margin: CGFloat = 100
    private let windowMinutes = 120.0

    private var windowStart: Date {
        Date(timeIntervalSince1970: (model.now.timeIntervalSince1970 / 1800).rounded(.down) * 1800)
    }

    private var focusedProgram: (ChannelDef, Program)? {
        guard let focused, let store = model.store else { return nil }
        for channel in model.channels {
            if let program = store.programs(for: channel.id).first(where: { $0.id == focused }) {
                return (channel, program)
            }
        }
        return nil
    }

    var body: some View {
        GeometryReader { geo in
            let gridWidth = geo.size.width - 2 * margin - channelColumn
            let perMinute = gridWidth / windowMinutes
            VStack(alignment: .leading, spacing: 0) {
                header.padding(.top, 54)
                timeHeader(perMinute: perMinute).padding(.top, 26)
                ScrollViewReader { proxy in
                    ScrollView(.vertical, showsIndicators: false) {
                        LazyVStack(spacing: 6) {
                            ForEach(model.channels) { channel in
                                row(channel, perMinute: perMinute).id(channel.id)
                            }
                        }
                        .padding(.vertical, 6)
                    }
                    .onAppear { openOnCurrent(proxy) }
                }
                footer.padding(.top, 18).padding(.bottom, 50)
            }
            .padding(.horizontal, margin)
        }
        .onExitCommand { model.guideOpen = false }
    }

    /// Opens the grid with the channel being watched in the middle of the list and its program selected.
    private func openOnCurrent(_ proxy: ScrollViewProxy) {
        guard let channel = model.channel else { return }
        proxy.scrollTo(channel.id, anchor: .center)
        guard let program = model.store?.current(on: channel.id, at: model.now) else { return }
        // The row has to be on screen before it can take the selection.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) {
            proxy.scrollTo(channel.id, anchor: .center)
            focused = program.id
        }
    }

    /// Tape-deck lettering: white, capitals, even spacing, a faint glow.
    private func deck(_ text: String, size: CGFloat = 38, glow: Bool = true) -> some View {
        Text(text.uppercased())
            .font(.system(size: size, weight: .medium, design: .monospaced))
            .tracking(2).lineLimit(1)
            .shadow(color: .white.opacity(glow ? 0.45 : 0), radius: 5)
    }

    private var header: some View {
        HStack {
            deck("PLAY \u{25B6}  QUONDEX TV", size: 44)
            Spacer()
            deck("SP  \(Clock.timeAMPM.string(from: model.now))", size: 44)
        }
    }

    /// Two lines about the selected show, and the date stamp in the corner.
    private var footer: some View {
        HStack(alignment: .bottom) {
            VStack(alignment: .leading, spacing: 8) {
                if let (channel, program) = focusedProgram {
                    deck("CH \(String(format: "%02d", channel.number))  \(channel.name)   \(Clock.time.string(from: program.start)) - \(Clock.timeAMPM.string(from: program.slotEnd))")
                    deck(detail(program)).minimumScaleFactor(0.6)
                } else {
                    deck(" "); deck(" ")
                }
            }
            Spacer(minLength: 30)
            Text(Self.stamp.string(from: model.now).uppercased())
                .font(.system(size: 38, weight: .medium, design: .monospaced)).tracking(2)
                .foregroundStyle(Theme.stamp).shadow(color: Theme.stamp.opacity(0.6), radius: 5)
                .fixedSize()
        }
    }

    private func detail(_ program: Program) -> String {
        let e = program.episode
        if e.file != nil { return "\(e.series)  \(e.title)" }
        if e.isMovie { return "\(e.series)  \(e.detailLine)" }
        return "\(e.series)  S\(e.season) E\(e.number)  \(e.title)"
    }

    private static let stamp: DateFormatter = {
        let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "MMM d yyyy"; return f
    }()

    private func timeHeader(perMinute: CGFloat) -> some View {
        HStack(spacing: 0) {
            deck("CH", size: 28).frame(width: channelColumn, alignment: .leading).padding(.leading, 14)
            ForEach(0..<4, id: \.self) { index in
                deck(Clock.timeAMPM.string(from: windowStart.addingTimeInterval(Double(index) * 1800)), size: 28)
                    .frame(width: perMinute * 30, alignment: .leading)
            }
        }
        .frame(height: 44)
    }

    private func row(_ channel: ChannelDef, perMinute: CGFloat) -> some View {
        let start = windowStart
        let end = start.addingTimeInterval(windowMinutes * 60)
        let programs = model.store?.programs(for: channel.id, from: start, to: end) ?? []
        let watching = channel.id == model.channel?.id
        return HStack(spacing: 0) {
            HStack(spacing: 14) {
                deck("\(channel.number)", size: 30, glow: !watching).frame(width: 62, alignment: .leading)
                deck(channel.name, size: 26, glow: !watching).minimumScaleFactor(0.6)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 12)
            .frame(width: channelColumn - 6, height: rowHeight)
            .foregroundStyle(watching ? Color.black : Color.white)
            .background(watching ? Color.white : Color.black.opacity(0.35))
            .overlay(Rectangle().stroke(Color.white.opacity(0.75), lineWidth: 2))
            .padding(.trailing, 6)

            ForEach(programs) { program in
                let from = max(program.start, start), to = min(program.slotEnd, end)
                let width = max(10, CGFloat(to.timeIntervalSince(from) / 60) * perMinute)
                Button {
                    if let index = model.channels.firstIndex(where: { $0.id == channel.id }),
                       index != model.channelIndex {
                        model.tune(to: index)
                    }
                    model.guideOpen = false
                } label: {
                    HStack(spacing: 6) {
                        if program.start < start { Text("\u{25C0}").font(.system(size: 18)) }
                        Text(program.episode.series.uppercased())
                            .font(.system(size: 26, weight: .medium, design: .monospaced)).tracking(1).lineLimit(1)
                        Spacer(minLength: 0)
                        if program.slotEnd > end { Text("\u{25B6}").font(.system(size: 18)) }
                    }
                    .padding(.horizontal, 12)
                    .frame(width: width - 6, height: rowHeight, alignment: .leading)
                }
                .buttonStyle(GuideCellStyle(onNow: program.start <= model.now && model.now < program.slotEnd))
                .focused($focused, equals: program.id)
                .padding(.trailing, 6)
            }
            Spacer(minLength: 0)
        }
    }
}

struct GuideCellStyle: ButtonStyle {
    var onNow: Bool
    func makeBody(configuration: Configuration) -> some View {
        Cell(configuration: configuration, onNow: onNow)
    }

    struct Cell: View {
        let configuration: ButtonStyle.Configuration
        var onNow: Bool
        @Environment(\.isFocused) private var isFocused
        var body: some View {
            configuration.label
                .foregroundStyle(isFocused ? Color.black : Color.white)
                .background(isFocused ? Color.white : Color.black.opacity(onNow ? 0.2 : 0.4))
                .overlay(Rectangle().stroke(Color.white.opacity(onNow ? 0.85 : 0.55), lineWidth: 2))
                .shadow(color: .white.opacity(isFocused ? 0 : 0.3), radius: 4)
        }
    }
}
