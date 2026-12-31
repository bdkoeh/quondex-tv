import Foundation

/// One channel, as the home server's lineup describes it. The app only uses the number, id, name,
/// tagline and colour; the rest is for the schedule maker on the server.
public struct ChannelDef: Codable, Equatable, Identifiable {
    public var number: Int
    public var id: String
    public var name: String
    public var tagline: String?
    /// Hex colour for the channel's cards and guide row, like "#E4002B".
    public var color: String?
    /// Which commercial decades fit this channel, like ["80s", "90s"].
    public var adDecades: [String]?
    /// Shows start on multiples of this many minutes. Default 30.
    public var gridMinutes: Int?
    /// If waiting for the next grid mark would mean more filler than this,
    /// the next show starts on the next 5-minute mark instead. Default 16.
    public var maxFillerMinutes: Int?
    public var blocks: [Block]

    public struct Block: Codable, Equatable {
        public var name: String
        /// "mon".."sun". Left out means every day.
        public var days: [String]?
        /// "HH:mm" local time, 24-hour. An end at or before the start runs past midnight.
        public var start: String
        public var end: String
        public var gridMinutes: Int?
        public var shows: [ShowRef]
    }

    public struct ShowRef: Codable, Equatable {
        /// The series name exactly as Jellyfin shows it. For a movie list, any label for the list.
        public var series: String
        /// Movie titles exactly as Jellyfin shows them. When present this entry is a pool of
        /// movies instead of a series; add " (1977)" to a title to pick one of two with the same name.
        public var movies: [String]?
        /// "shuffle" (reruns in random order) or "sequential" (in order, looping). Default shuffle.
        public var order: String?
        /// Bigger number airs more often. Default 1.
        public var weight: Int?
        /// Only these seasons. Left out means all.
        public var seasons: [Int]?

        public init(series: String, order: String? = nil, weight: Int? = nil, seasons: [Int]? = nil,
                    movies: [String]? = nil) {
            self.series = series; self.order = order; self.weight = weight
            self.seasons = seasons; self.movies = movies
        }

        public var isSequential: Bool { order == "sequential" && movies == nil }
    }
}

public struct Episode: Codable, Equatable, Identifiable {
    public var id: String
    public var series: String
    public var season: Int
    public var number: Int
    public var title: String
    public var duration: TimeInterval
    /// Set for movies only (then `series` and `title` are both the movie's title).
    public var year: Int?
    /// The language it was made in, as a three-letter code ("eng", "jpn"), when the home server says.
    public var language: String? = nil
    /// Set when this is not a Jellyfin item but a video beside the commercials (the weather channel),
    /// which plays over and over for the whole program. `loop` is how long one pass runs.
    public var file: String? = nil
    public var loop: TimeInterval? = nil
    /// How much to darken the picture, 0 to 0.9 (the sleep channel).
    public var dim: Double? = nil

    public var isMovie: Bool { year != nil }

    /// Audio languages to ask the player for, best first: the original language, then English.
    public var audioLanguages: [String] {
        let short = ["eng": "en", "jpn": "ja", "kor": "ko", "zho": "zh", "fra": "fr", "deu": "de",
                     "ita": "it", "spa": "es", "rus": "ru"]
        var list: [String] = []
        var first = language ?? "eng"
        #if DEBUG
        if let forced = ProcessInfo.processInfo.environment["QTV_LANGUAGE"] { first = forced }   // testing aid
        #endif
        for code in [first, "eng"] where !list.contains(code) {
            list.append(code)
            if let two = short[code] { list.append(two) }
        }
        return list
    }

    public init(id: String, series: String, season: Int, number: Int, title: String,
                duration: TimeInterval, year: Int? = nil) {
        self.id = id; self.series = series; self.season = season
        self.number = number; self.title = title; self.duration = duration; self.year = year
    }
}

/// One scheduled airing. The episode plays from `start` to `episodeEnd`;
/// idents and commercials fill the rest until `slotEnd`, when the next show starts.
public struct Program: Codable, Equatable, Identifiable {
    public var channelID: String
    public var block: String
    public var episode: Episode
    public var start: Date
    public var episodeEnd: Date
    public var slotEnd: Date
    /// Commercial breaks chosen by the home server: inside the episode and after it.
    /// Nil when the server had no commercials to air: the channel card fills the time after the episode.
    public var breaks: [ProgramBreak]? = nil

    public var id: String { "\(channelID)@\(Int(start.timeIntervalSince1970))" }
    public var fillerDuration: TimeInterval { slotEnd.timeIntervalSince(episodeEnd) }

    /// What should be on screen at a moment of this program.
    public enum Moment: Equatable {
        /// The episode itself, at this many seconds in. `segment` counts the stretches between breaks.
        case episode(position: TimeInterval, segment: Int)
        /// A commercial, this many seconds in. `key` names it within the program.
        case commercial(file: String, offset: TimeInterval, key: String)
        /// The second of quiet around commercials, or after everything has aired.
        case pause
    }

    /// Follows the breaks to say what airs at `now`. Only meaningful when `breaks` is set.
    public func moment(at now: Date) -> Moment {
        let wall = now.timeIntervalSince(start)
        var clock: TimeInterval = 0      // time on the wall since the program began
        var position: TimeInterval = 0   // how far into the episode we are
        let ordered = (breaks ?? []).sorted { $0.at < $1.at }
        for (index, one) in ordered.enumerated() {
            let stretch = max(0, min(one.at, episode.duration) - position)
            if wall < clock + stretch { return .episode(position: position + wall - clock, segment: index) }
            clock += stretch
            position += stretch
            var adStart = clock + 1
            for (number, ad) in one.ads.enumerated() {
                if wall < adStart { return .pause }
                if wall < adStart + ad.duration {
                    return .commercial(file: ad.file, offset: wall - adStart, key: "\(index)-\(number)")
                }
                adStart += ad.duration + 1
            }
            if wall < clock + one.length { return .pause }
            clock += one.length
        }
        let rest = episode.duration - position
        if rest > 0, wall < clock + rest { return .episode(position: position + wall - clock, segment: ordered.count) }
        return .pause
    }
}

/// One commercial break: where in the episode it falls and what airs in it.
public struct ProgramBreak: Codable, Equatable {
    public struct Ad: Codable, Equatable {
        public var file: String
        public var duration: TimeInterval
        public init(file: String, duration: TimeInterval) { self.file = file; self.duration = duration }
    }
    /// Seconds into the episode; equal to its running time for the break after it.
    public var at: TimeInterval
    public var ads: [Ad]
    public init(at: TimeInterval, ads: [Ad]) { self.at = at; self.ads = ads }
    /// A second of quiet before each commercial and after the last.
    public var length: TimeInterval { ads.isEmpty ? 0 : ads.reduce(1) { $0 + $1.duration + 1 } }
}
