import Foundation
import SwiftUI
import CableCore

@MainActor
final class TVModel: ObservableObject {
    enum Phase: Equatable { case signedOut, loading(String), failed(String), ready }
    enum Mode: Equatable { case show, filler, trouble }

    @Published var phase: Phase = .loading("Warming up the picture tube…")
    @Published var channels: [ChannelDef] = []
    @Published var channelIndex = 0
    /// The clock for what is drawn. It moves once a minute (and on a channel change), so the guide and
    /// banner are not redrawn every second; `clock` below is the one that runs the channel.
    @Published var now = Date()
    private var clock = Date()
    @Published var onAir: Program?
    @Published var mode: Mode = .filler
    /// True while a commercial is on screen during a break.
    @Published var fillerPicture = false
    @Published var bannerVisible = false
    /// Captions on or off; remembered between launches.
    @Published var captionsOn = UserDefaults.standard.bool(forKey: "captions")
    /// English captions on programs made in another language: on unless switched off.
    private var foreignCaptionsOn = UserDefaults.standard.object(forKey: "foreignCaptions") as? Bool ?? true
    /// Short note shown after the captions button is pressed.
    @Published var captionNote: String?
    private var captionNoteTask: Task<Void, Never>?
    /// The Play/Pause menu: captions, and the audio tracks when the program has several.
    struct Option: Identifiable, Equatable {
        var id: String
        var label: String
        var chosen: Bool
        var audioIndex: Int32?
    }
    @Published var options: [Option]?
    @Published var optionIndex = 0
    private var optionsTask: Task<Void, Never>?
    /// The audio track chosen by hand for a show, by the track's name. Remembered between launches.
    private var audioChoices = UserDefaults.standard.dictionary(forKey: "audioChoices") as? [String: String] ?? [:]
    @Published var staticVisible = false
    @Published var guideOpen = false
    @Published var signInError: String?
    @Published var signingIn = false

    let player = VLCController()
    private(set) var store: ScheduleStore?
    private var client: JellyfinClient?
    private var timer: Timer?
    private var bannerTask: Task<Void, Never>?
    /// Which piece of a program with server-chosen breaks is playing.
    private var playKey: String?
    private var clockOffset: TimeInterval = 0

    private func currentTime() -> Date { Date().addingTimeInterval(clockOffset) }

    var commercialsAddress: String {
        #if DEBUG
        if let address = ProcessInfo.processInfo.environment["QTV_ADS"], !address.isEmpty { return address }
        #endif
        return defaults.string(forKey: "commercials") ?? "http://tv-server.local:8098/commercials/"
    }
    /// Where the home server publishes the channel lineup; the schedule sits beside it.
    var lineupAddress: String {
        #if DEBUG
        if let address = ProcessInfo.processInfo.environment["QTV_LINEUP"], !address.isEmpty { return address }
        #endif
        return defaults.string(forKey: "lineup") ?? "http://tv-server.local:8098/cable/lineup.json"
    }
    /// Seconds watched that have not been reported yet, and what they were spent on.
    private var watched: (program: Program, number: Int, ads: Bool, seconds: Int)?
    private var lineupData: Data?
    private var scheduleData: Data?
    /// What each server file was stamped with when last fetched, so an unchanged one is not sent again.
    private var stamps: [String: String] = [:]
    private var lastRefresh = Date.distantPast
    private var started = false
    private let defaults = UserDefaults.standard

    var channel: ChannelDef? { channels.indices.contains(channelIndex) ? channels[channelIndex] : nil }

    var serverAddress: String {
        get { defaults.string(forKey: "server") ?? "http://tv-server.local:8096" }
        set { defaults.set(newValue, forKey: "server") }
    }

    private var deviceID: String {
        if let id = defaults.string(forKey: "deviceID") { return id }
        let id = UUID().uuidString
        defaults.set(id, forKey: "deviceID")
        return id
    }

    private var savedToken: String? {
        #if DEBUG
        if let token = ProcessInfo.processInfo.environment["QTV_TOKEN"], !token.isEmpty { return token }
        #endif
        return defaults.string(forKey: "token")
    }

    // MARK: Starting up

    func start() {
        guard !started else { return }
        #if DEBUG
        if let address = ProcessInfo.processInfo.environment["QTV_SERVER"], !address.isEmpty { serverAddress = address }
        #endif
        guard let token = savedToken, let url = URL(string: serverAddress) else {
            phase = .signedOut
            return
        }
        started = true
        client = JellyfinClient(baseURL: url, token: token, deviceID: deviceID)
        phase = .loading("Scanning for channels…")
        Task { await load() }
    }

    func signIn(server: String, username: String, password: String) {
        let trimmed = server.trimmingCharacters(in: .whitespaces)
        guard let url = URL(string: trimmed), url.scheme != nil else {
            signInError = "That server address does not look right."
            return
        }
        signingIn = true
        signInError = nil
        Task {
            do {
                let token = try await JellyfinClient(baseURL: url, deviceID: deviceID)
                    .signIn(username: username, password: password)
                serverAddress = trimmed
                defaults.set(token, forKey: "token")
                signingIn = false
                start()
            } catch {
                signingIn = false
                signInError = error.localizedDescription
            }
        }
    }

    func signOut() {
        timer?.invalidate()
        player.stop()
        defaults.removeObject(forKey: "token")
        started = false
        phase = .signedOut
    }

    private var supportFolder: URL {
        let folder = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("QuondexTV", isDirectory: true)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        return folder
    }

    private enum Fetched { case fresh(Data), unchanged, unreachable }

    /// Asks the home server for a file, saying which copy the app already has: an unchanged file comes
    /// back as a one-line "same as before" instead of the whole thing.
    private func fetch(_ url: URL) async -> Fetched {
        var request = URLRequest(url: url, timeoutInterval: 12)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        if let stamp = stamps[url.absoluteString] { request.setValue(stamp, forHTTPHeaderField: "If-None-Match") }
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse else { return .unreachable }
        if http.statusCode == 304 { return .unchanged }
        guard http.statusCode == 200 else { return .unreachable }
        stamps[url.absoluteString] = http.value(forHTTPHeaderField: "Etag")
        return .fresh(data)
    }

    private var scheduleAddress: URL? {
        URL(string: lineupAddress).flatMap { URL(string: "../schedule/schedule.json", relativeTo: $0)?.absoluteURL }
    }

    /// The lineup and schedule from the home server, else (the first time only) the copies kept from
    /// last time. Each is read once, away from the screen's own thread. Returns what changed.
    private func loadFromServer(useCache: Bool) async -> (channels: [ChannelDef]?, programs: [String: [Program]]?) {
        let folder = supportFolder
        var lineupBytes: Data?, scheduleBytes: Data?
        if let url = URL(string: lineupAddress), case .fresh(let data) = await fetch(url) { lineupBytes = data }
        if let url = scheduleAddress, case .fresh(let data) = await fetch(url) { scheduleBytes = data }
        let lineupCache = folder.appendingPathComponent("lineup.json")
        let scheduleCache = folder.appendingPathComponent("server-schedule.json")
        let haveLineup = lineupData, haveSchedule = scheduleData
        let result = await Task.detached(priority: .userInitiated) { () -> (Data?, [ChannelDef]?, Data?, [String: [Program]]?) in
            var channels: [ChannelDef]?, programs: [String: [Program]]?
            var lineupUsed: Data?, scheduleUsed: Data?
            for (fresh, data) in [(true, lineupBytes), (false, useCache ? try? Data(contentsOf: lineupCache) : nil)] {
                guard channels == nil, let data, data != haveLineup,
                      let decoded = try? JSONDecoder().decode(Lineup.self, from: data), !decoded.channels.isEmpty else { continue }
                channels = decoded.channels.sorted { $0.number < $1.number }
                lineupUsed = data
                if fresh { try? data.write(to: lineupCache, options: .atomic) }
            }
            for (fresh, data) in [(true, scheduleBytes), (false, useCache ? try? Data(contentsOf: scheduleCache) : nil)] {
                guard programs == nil, let data, data != haveSchedule,
                      let decoded = try? JSONDecoder().decode(ServerSchedule.self, from: data) else { continue }
                programs = decoded.programs
                scheduleUsed = data
                if fresh { try? data.write(to: scheduleCache, options: .atomic) }
            }
            return (lineupUsed, channels, scheduleUsed, programs)
        }.value
        if let data = result.0 { lineupData = data }
        if let data = result.2 { scheduleData = data }
        return (result.1, result.3)
    }

    /// Picks up lineup and schedule changes made on the server while the app is running.
    func refresh() {
        guard phase == .ready, Date().timeIntervalSince(lastRefresh) > 60 else { return }
        lastRefresh = Date()
        Task {
            let (newChannels, newPrograms) = await loadFromServer(useCache: false)
            guard phase == .ready, let old = store else { return }
            if let newChannels {
                let number = channel?.number
                let store = ScheduleStore(channels: newChannels, programs: newPrograms ?? old.serverPrograms)
                self.store = store
                channels = store.channels
                if let index = channels.firstIndex(where: { $0.number == number }) {
                    channelIndex = index
                } else {
                    tune(to: 0)
                }
            } else if let newPrograms {
                old.serverPrograms = newPrograms
                now = clock   // the guide may be showing what just changed
            }
        }
    }

    // MARK: Viewing report

    /// Counts a second of viewing. Sent to the home server in chunks so whoever programmes the
    /// channels can see what actually gets watched. Nothing goes to Jellyfin or outside the house.
    private func countViewing() {
        guard phase == .ready, let program = onAir, let channel, mode != .trouble else { return }
        let ads = mode == .filler
        if let current = watched, current.program.id != program.id || current.ads != ads {
            reportViewing(why: current.program.channelID == program.channelID ? "next" : "leave")
        }
        if watched == nil { watched = (program, channel.number, ads, 0) }
        watched?.seconds += 1
        if let seconds = watched?.seconds, seconds >= 300 { reportViewing(why: "still") }
    }

    /// Sends what has been counted so far. `why` is "still" (still watching), "next" (the
    /// channel moved on), "leave" (channel changed) or "close" (app left the screen).
    func reportViewing(why: String) {
        guard let current = watched else { return }
        watched = nil
        guard current.seconds >= 3, let lineupURL = URL(string: lineupAddress),
              var parts = URLComponents(url: lineupURL.deletingLastPathComponent().appendingPathComponent("watch"),
                                        resolvingAgainstBaseURL: false) else { return }
        let episode = current.program.episode
        parts.queryItems = [
            URLQueryItem(name: "ch", value: current.program.channelID),
            URLQueryItem(name: "n", value: String(current.number)),
            URLQueryItem(name: "block", value: current.program.block),
            URLQueryItem(name: "series", value: episode.series),
            URLQueryItem(name: "ep", value: episode.isMovie ? "" : "S\(episode.season)E\(episode.number)"),
            URLQueryItem(name: "kind", value: current.ads ? "ads" : (episode.isMovie ? "movie" : "show")),
            URLQueryItem(name: "s", value: String(current.seconds)),
            URLQueryItem(name: "why", value: why),
        ]
        guard let url = parts.url else { return }
        var request = URLRequest(url: url, timeoutInterval: 8)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: request).resume()
    }

    private func load() async {
        guard let client else { return }
        // Files the app kept when it still made a schedule of its own.
        for old in ["catalog.json", "schedule.json", "commercials.json"] {
            try? FileManager.default.removeItem(at: supportFolder.appendingPathComponent(old))
        }
        let (loaded, programs) = await loadFromServer(useCache: true)
        lastRefresh = Date()
        guard let loaded, !loaded.isEmpty, let programs else {
            started = false
            phase = .failed("Could not reach the home server for the channel lineup and schedule.")
            return
        }
        let store = ScheduleStore(channels: loaded, programs: programs)
        self.store = store
        channels = store.channels
        let savedNumber = defaults.integer(forKey: "channelNumber")
        channelIndex = channels.firstIndex { $0.number == savedNumber } ?? 0
        #if DEBUG
        if let wanted = ProcessInfo.processInfo.environment["QTV_CHANNEL"].flatMap({ Int($0) }),
           let index = channels.firstIndex(where: { $0.number == wanted }) {
            channelIndex = index   // Testing aid: start on this channel.
        }
        #endif

        player.onEnded = { [weak self] in self?.playerFinished() }
        player.onError = { [weak self] in self?.playerFailed() }
        phase = .ready
        tune(to: channelIndex)
        // The picture is already up; meanwhile make sure Jellyfin still accepts the saved sign-in.
        Task {
            if await client.signInStillGood() == false {
                timer?.invalidate()
                player.stop()
                started = false
                defaults.removeObject(forKey: "token")
                signInError = "Please sign in again."
                phase = .signedOut
            }
        }
        #if DEBUG
        if ProcessInfo.processInfo.environment["QTV_GUIDE"] != nil { guideOpen = true }
        if ProcessInfo.processInfo.environment["QTV_OPTIONS"] != nil {
            // Testing aid: open the captions and audio menu once the picture is up.
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 12_000_000_000)
                self.toggleOptions()
            }
        }
        if ProcessInfo.processInfo.environment["QTV_SEEK_BREAK"] != nil,
           let program = store.programs(for: channels[channelIndex].id)
               .first(where: { $0.slotEnd > Date() && ($0.breaks?.count ?? 0) > 1 }),
           let first = program.breaks?.sorted(by: { $0.at < $1.at }).first {
            // Testing aid: jump the clock to just before a commercial break inside an episode.
            clockOffset = program.start.addingTimeInterval(first.at - 12).timeIntervalSinceNow
            tune(to: channelIndex)
        }
        if ProcessInfo.processInfo.environment["QTV_SEEK_FILLER"] != nil,
           let program = store.current(on: channels[channelIndex].id, at: Date()) {
            // Testing aid: jump the clock to just before this show ends.
            clockOffset = program.episodeEnd.timeIntervalSinceNow - 8
            tune(to: channelIndex)
        }
        #endif
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.tick() }
        }
    }

    // MARK: Watching

    func tune(to index: Int) {
        guard !channels.isEmpty else { return }
        channelIndex = (index % channels.count + channels.count) % channels.count
        defaults.set(channels[channelIndex].number, forKey: "channelNumber")
        staticVisible = true
        closeOptions()
        onAir = nil
        clock = currentTime()
        now = clock
        begin(store?.current(on: channels[channelIndex].id, at: clock))
        Task {
            try? await Task.sleep(nanoseconds: 450_000_000)
            staticVisible = false
        }
        showBanner()
    }

    func channelUp() { tune(to: channelIndex + 1) }
    func channelDown() { tune(to: channelIndex - 1) }

    /// A program made in a language other than English.
    private func isForeign(_ program: Program?) -> Bool {
        guard let language = program?.episode.language else { return false }
        return language != "eng"
    }

    /// Whether captions should show on this program: the viewer's choice, kept apart for
    /// programs made in another language, where only English captions are of use.
    private func setCaptionRule(for program: Program) {
        let foreign = isForeign(program)
        player.captions = foreign ? foreignCaptionsOn : captionsOn
        player.englishCaptionsOnly = foreign
    }

    /// The Play/Pause button: captions on or off.
    func toggleCaptions() {
        let on: Bool
        if isForeign(onAir) {
            foreignCaptionsOn.toggle()
            defaults.set(foreignCaptionsOn, forKey: "foreignCaptions")
            on = foreignCaptionsOn
        } else {
            captionsOn.toggle()
            defaults.set(captionsOn, forKey: "captions")
            on = captionsOn
        }
        let found = player.setCaptions(on)
        captionNote = on && mode == .show && !found ? "No captions in this program" : nil
        captionNoteTask?.cancel()
        captionNoteTask = Task { @MainActor in
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            if !Task.isCancelled { captionNote = nil }
        }
    }

    /// The Play/Pause button opens the menu; pressing it again closes it.
    func toggleOptions() {
        if options != nil { closeOptions() } else { optionIndex = 0; buildOptions() }
    }

    func closeOptions() {
        options = nil
        optionsTask?.cancel()
    }

    private func buildOptions() {
        var rows = [Option(id: "captions", label: "Captions", chosen: isForeign(onAir) ? foreignCaptionsOn : captionsOn)]
        let tracks = mode == .show ? player.audioTracks() : []
        if tracks.count > 1 {
            let current = player.currentAudioTrack
            rows += tracks.map { Option(id: "audio\($0.index)", label: $0.name, chosen: $0.index == current, audioIndex: $0.index) }
        }
        options = rows
        optionIndex = min(optionIndex, rows.count - 1)
        optionsTask?.cancel()
        optionsTask = Task { @MainActor in
            try? await Task.sleep(nanoseconds: 10_000_000_000)
            if !Task.isCancelled { options = nil }
        }
    }

    func moveOption(_ step: Int) {
        guard let options else { return }
        optionIndex = (optionIndex + step + options.count) % options.count
        buildOptions()
    }

    func chooseOption() {
        guard let options, options.indices.contains(optionIndex) else { return }
        let row = options[optionIndex]
        if let index = row.audioIndex {
            player.setAudioTrack(index, name: row.label)
            if let series = onAir?.episode.series {
                audioChoices[series] = row.label
                defaults.set(audioChoices, forKey: "audioChoices")
            }
            // The player needs a moment before it reports the new track.
            self.options = options.map { var o = $0; if o.audioIndex != nil { o.chosen = o.id == row.id }; return o }
            optionsTask?.cancel()
            optionsTask = Task { @MainActor in
                try? await Task.sleep(nanoseconds: 10_000_000_000)
                if !Task.isCancelled { self.options = nil }
            }
        } else {
            toggleCaptions()
            buildOptions()
        }
    }

    func showBanner() {
        bannerVisible = true
        bannerTask?.cancel()
        bannerTask = Task {
            try? await Task.sleep(nanoseconds: 6_000_000_000)
            if !Task.isCancelled { bannerVisible = false }
        }
    }

    func upNext() -> Program? {
        guard let onAir, let channel else { return nil }
        return store?.next(on: channel.id, after: onAir)
    }

    private func tick() {
        clock = currentTime()
        if Int(clock.timeIntervalSince1970 / 60) != Int(now.timeIntervalSince1970 / 60) { now = clock }
        guard let store, let channel else { return }
        if Date().timeIntervalSince(lastRefresh) > 300 { refresh() }
        let program = store.current(on: channel.id, at: clock)
        if program?.id != onAir?.id {
            begin(program)
        } else if let program, program.breaks != nil {
            follow(program)
        } else if mode == .show, let program, program.episode.file == nil, clock > program.episodeEnd.addingTimeInterval(20) {
            enterFiller()
        }
        countViewing()
    }

    /// Joins the program wherever it is right now: this is live television.
    private func begin(_ program: Program?) {
        onAir = program
        if let program, program.episode.file != nil {
            playKey = nil
            playLoop(program)
            return
        }
        guard let program, let client, let url = client.streamURL(episodeID: program.episode.id) else {
            mode = .trouble
            player.stop()
            return
        }
        playKey = nil
        if program.breaks != nil {
            follow(program)
            return
        }
        let offset = clock.timeIntervalSince(program.start)
        if offset < program.episode.duration - 3 {
            mode = .show
            setCaptionRule(for: program)
            player.play(url: url, offset: max(0, offset), languages: program.episode.audioLanguages,
                        audio: audioChoices[program.episode.series])
        } else {
            enterFiller()
        }
    }

    /// A video that loops for the whole program (the weather channel), joined where the loop is by the clock.
    private func playLoop(_ program: Program) {
        guard let file = program.episode.file, let base = URL(string: commercialsAddress) else { mode = .trouble; return }
        mode = .show
        fillerPicture = false
        player.captions = false
        let length = program.episode.loop ?? 0
        let offset = length > 5 ? clock.timeIntervalSince(program.start).truncatingRemainder(dividingBy: length) : 0
        // The address changes each hour so the player never reuses an older forecast.
        var address = URLComponents(url: base.appendingPathComponent(file), resolvingAgainstBaseURL: false)
        address?.queryItems = [URLQueryItem(name: "t", value: String(Int(program.start.timeIntervalSince1970)))]
        player.play(url: address?.url ?? base.appendingPathComponent(file), offset: max(0, offset), repeats: true)
    }

    /// A program whose commercial breaks the home server chose: the episode in stretches, with
    /// commercials between them and after it. Starts each piece once, wherever it is by now.
    private func follow(_ program: Program) {
        switch program.moment(at: clock) {
        case .episode(let position, let segment):
            let key = "episode-\(segment)"
            guard playKey != key else { return }
            playKey = key
            guard let url = client?.streamURL(episodeID: program.episode.id) else { mode = .trouble; return }
            mode = .show
            fillerPicture = false
            setCaptionRule(for: program)
            player.play(url: url, offset: max(0, position), languages: program.episode.audioLanguages,
                        audio: audioChoices[program.episode.series])
        case .commercial(let file, let offset, let key):
            guard playKey != key, let base = URL(string: commercialsAddress) else { return }
            playKey = key
            mode = .filler
            fillerPicture = true
            player.play(url: base.appendingPathComponent(file), offset: max(0, offset))
        case .pause:
            break
        }
    }

    /// The channel card ("We'll be right back") until the next show: only for a program the server
    /// gave no commercials.
    private func enterFiller() {
        mode = .filler
        fillerPicture = false
        player.stop()
    }

    private func playerFinished() {
        if onAir?.breaks != nil { return }   // follow() moves on by the clock
        if let program = onAir, program.episode.file != nil { playLoop(program); return }
        if mode == .show { enterFiller() }
    }

    private func playerFailed() {
        if mode == .filler { fillerPicture = false }
        if mode == .show { mode = .trouble }
    }
}
