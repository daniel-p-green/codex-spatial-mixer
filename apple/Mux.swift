// Keep Apple's APAC sample descriptions, priming and channel layout intact.
// Only the first video track is taken from the picture asset.
import AVFoundation
import Foundation

struct MuxError: LocalizedError {
    let errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

func mux(_ videoURL: URL, _ audioURL: URL, _ output: URL) async throws {
    let picture = AVURLAsset(url: videoURL)
    let sound = AVURLAsset(url: audioURL)
    let composition = AVMutableComposition()
    guard let video = try await picture.loadTracks(withMediaType: .video).first,
          let audio = try await sound.loadTracks(withMediaType: .audio).first else {
        throw MuxError("An input has no readable picture or audio track.")
    }
    let vr = try await video.load(.timeRange)
    let ar = try await audio.load(.timeRange)
    let fps = try await video.load(.nominalFrameRate)
    let tolerance = 1 / Double(fps > 0 ? fps : 30)
    guard abs(vr.duration.seconds - ar.duration.seconds) <= tolerance else {
        throw MuxError("Picture (\(vr.duration.seconds)s) and mix (\(ar.duration.seconds)s) differ by more than one frame.")
    }
    guard let v = composition.addMutableTrack(withMediaType: .video, preferredTrackID: kCMPersistentTrackID_Invalid),
          let a = composition.addMutableTrack(withMediaType: .audio, preferredTrackID: kCMPersistentTrackID_Invalid) else {
        throw MuxError("Could not create the video and APAC tracks.")
    }
    try v.insertTimeRange(vr, of: video, at: .zero)
    v.preferredTransform = try await video.load(.preferredTransform)
    try a.insertTimeRange(ar, of: audio, at: .zero)

    guard let exporter = AVAssetExportSession(asset: composition, presetName: AVAssetExportPresetPassthrough),
          exporter.supportedFileTypes.contains(.mp4) else {
        throw MuxError("This picture codec cannot be copied into MP4. Use HEVC or H.264 video.")
    }
    exporter.shouldOptimizeForNetworkUse = true
    try await exporter.export(to: output, as: .mp4)
}

do {
    let paths = CommandLine.arguments.dropFirst().map { URL(fileURLWithPath: $0) }
    guard paths.count == 3 else { throw MuxError("Expected video, APAC and output paths.") }
    try await mux(paths[0], paths[1], paths[2])
} catch {
    FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
    exit(1)
}
