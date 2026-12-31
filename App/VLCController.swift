import UIKit
import SwiftUI
import TVVLCKit

/// Wraps the VLC engine, which plays the files as they are (MKV, HEVC, DTS and so on).
final class VLCController: NSObject, VLCMediaPlayerDelegate {
    let view: UIView = {
        let v = UIView()
        v.backgroundColor = .black
        v.isUserInteractionEnabled = false
        return v
    }()
    /// Caption text at about 1/26 of the picture height (VLC's own default, 1/16, is far too big on a TV).
    private let player = VLCMediaPlayer(options: ["--freetype-rel-fontsize=26", "--freetype-outline-thickness=2"])
    var onEnded: (() -> Void)?
    var onError: (() -> Void)?
    /// Whether captions should show when the program has them.
    var captions = UserDefaults.standard.bool(forKey: "captions")
    /// Show captions only when the program has English ones (for programs in another language).
    var englishCaptionsOnly = false

    override init() {
        super.init()
        player.drawable = view
        player.delegate = self
    }

    /// The audio track the viewer chose for this show, by name; picked again once playback starts.
    private var wantedAudio: String?
    private var wantedLanguages: [String] = []
    private static let languageNames = ["eng": "english", "jpn": "japanese", "kor": "korean", "zho": "chinese",
                                        "fra": "french", "deu": "german", "ita": "italian", "spa": "spanish", "rus": "russian"]

    /// `languages` are audio languages to prefer, best first; `audio` is a track the viewer chose before.
    func play(url: URL, offset: TimeInterval, languages: [String] = [], audio: String? = nil, repeats: Bool = false) {
        wantedAudio = audio
        wantedLanguages = languages
        let media = VLCMedia(url: url)
        if !languages.isEmpty { media.addOption(":audio-language=\(languages.joined(separator: ","))") }
        media.addOption(":start-time=\(String(format: "%.1f", offset))")
        media.addOption(":network-caching=1500")
        if repeats { media.addOption(":input-repeat=65535") }
        if captions {
            media.addOption(englishCaptionsOnly ? ":sub-language=eng,en" : ":sub-language=eng,en,any")
        } else {
            media.addOption(":sub-track-id=-1")
        }
        player.media = media
        player.play()
    }

    func stop() {
        guard player.media != nil else { return }
        player.stop()
    }

    /// Turns captions on or off for what is playing. Returns false when it has none to show.
    @discardableResult
    func setCaptions(_ on: Bool) -> Bool {
        captions = on
        guard on else { player.currentVideoSubTitleIndex = -1; return true }
        guard let track = preferredCaptionTrack() else { return false }
        if player.currentVideoSubTitleIndex != track { player.currentVideoSubTitleIndex = track }
        return true
    }

    /// The audio tracks of what is playing, as the file names them.
    func audioTracks() -> [(index: Int32, name: String)] {
        let indexes = (player.audioTrackIndexes as? [NSNumber] ?? []).map { $0.int32Value }
        let names = player.audioTrackNames as? [String] ?? []
        return zip(indexes, names + Array(repeating: "Audio", count: max(0, indexes.count - names.count)))
            .filter { $0.0 >= 0 }.map { (index: $0.0, name: $0.1) }
    }

    var currentAudioTrack: Int32 { player.currentAudioTrackIndex }

    func setAudioTrack(_ index: Int32, name: String) {
        wantedAudio = name
        player.currentAudioTrackIndex = index
    }

    /// English full captions when the file names them; otherwise its first caption track.
    private func preferredCaptionTrack() -> Int32? {
        let indexes = (player.videoSubTitlesIndexes as? [NSNumber] ?? []).map { $0.int32Value }
        let names = (player.videoSubTitlesNames as? [String] ?? []).map { $0.lowercased() }
        let tracks = zip(indexes, names + Array(repeating: "", count: max(0, indexes.count - names.count)))
            .filter { $0.0 >= 0 }
        let partial: (String) -> Bool = { $0.contains("forced") || $0.contains("sign") || $0.contains("song") }
        let english = tracks.first { $0.1.contains("eng") && !partial($0.1) }?.0
        if englishCaptionsOnly { return english }
        return english ?? tracks.first { !partial($0.1) }?.0 ?? tracks.first?.0
    }

    func mediaPlayerStateChanged(_ aNotification: Notification) {
        let state = player.state
        if state == .playing {
            if captions, englishCaptionsOnly {
                let track = preferredCaptionTrack() ?? -1
                if player.currentVideoSubTitleIndex != track { player.currentVideoSubTitleIndex = track }
            } else if captions, player.currentVideoSubTitleIndex < 0, let track = preferredCaptionTrack() {
                player.currentVideoSubTitleIndex = track
            } else if !captions, player.currentVideoSubTitleIndex >= 0 {
                // Some files switch their own captions on; off has to mean off.
                player.currentVideoSubTitleIndex = -1
            }
            let tracks = audioTracks()
            if let wantedAudio, let track = tracks.first(where: { $0.name == wantedAudio }) {
                if player.currentAudioTrackIndex != track.index { player.currentAudioTrackIndex = track.index }
            } else if tracks.count > 1 {
                // The first wanted language the file has; left alone when it has none of them.
                for name in wantedLanguages.compactMap({ Self.languageNames[$0] }) {
                    let matching = tracks.filter { $0.name.lowercased().contains(name) }
                    guard let first = matching.first else { continue }
                    if !matching.contains(where: { $0.index == player.currentAudioTrackIndex }) {
                        player.currentAudioTrackIndex = first.index
                    }
                    break
                }
            }
        }
        DispatchQueue.main.async { [weak self] in
            switch state {
            case .ended: self?.onEnded?()
            case .error: self?.onError?()
            default: break
            }
        }
    }
}

struct PlayerSurface: UIViewRepresentable {
    let controller: VLCController
    func makeUIView(context: Context) -> UIView { controller.view }
    func updateUIView(_ uiView: UIView, context: Context) {}
}
