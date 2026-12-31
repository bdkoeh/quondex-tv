import Foundation

/// The live lineup published on the home server: every channel, in the order the server keeps them.
public struct Lineup: Codable {
    public var channels: [ChannelDef]
    public init(channels: [ChannelDef]) { self.channels = channels }
}

/// The schedule file published by the home server: for each channel id, what airs when.
/// Times are seconds since 1970.
public struct ServerSchedule: Codable {
    public struct Entry: Codable {
        public var start: Double
        public var episodeEnd: Double
        public var slotEnd: Double
        public var block: String
        public var episode: Episode
        public var breaks: [ProgramBreak]?
    }
    public var generated: Double
    public var channels: [String: [Entry]]

    public var programs: [String: [Program]] {
        channels.reduce(into: [:]) { result, pair in
            result[pair.key] = pair.value.map {
                Program(channelID: pair.key, block: $0.block, episode: $0.episode,
                        start: Date(timeIntervalSince1970: $0.start),
                        episodeEnd: Date(timeIntervalSince1970: $0.episodeEnd),
                        slotEnd: Date(timeIntervalSince1970: $0.slotEnd), breaks: $0.breaks)
            }
        }
    }
}
