import Foundation

/// What is on each channel and when, as the home server scheduled it. The app makes no schedule of
/// its own: every screen in the house reads the same one.
public final class ScheduleStore {
    public let channels: [ChannelDef]
    /// Programs by channel id, in airing order.
    public var serverPrograms: [String: [Program]]

    public init(channels: [ChannelDef], programs: [String: [Program]] = [:]) {
        self.channels = channels.sorted { $0.number < $1.number }
        self.serverPrograms = programs
    }

    public func programs(for channelID: String) -> [Program] { serverPrograms[channelID] ?? [] }

    public func current(on channelID: String, at now: Date) -> Program? {
        programs(for: channelID).first { $0.start <= now && now < $0.slotEnd }
    }

    public func next(on channelID: String, after program: Program) -> Program? {
        programs(for: channelID).first { $0.start >= program.slotEnd }
    }

    public func programs(for channelID: String, from: Date, to: Date) -> [Program] {
        programs(for: channelID).filter { $0.slotEnd > from && $0.start < to }
    }
}
