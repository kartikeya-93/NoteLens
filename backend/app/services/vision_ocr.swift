import Foundation
import ImageIO
import Vision

struct Fragment: Encodable {
    let text: String
    let confidence: Float
    let x: Double
    let y: Double
    let height: Double
    let width: Double
    let readingRotation: Int?
}

func readingRotation(_ candidate: VNRecognizedText, width: Double, height: Double) -> Int? {
    let text = candidate.string
    guard text.count >= 6 else { return nil }
    let firstEnd = text.index(text.startIndex, offsetBy: 2)
    let lastStart = text.index(text.endIndex, offsetBy: -2)
    guard let first = try? candidate.boundingBox(for: text.startIndex..<firstEnd),
          let last = try? candidate.boundingBox(for: lastStart..<text.endIndex) else {
        return nil
    }
    let dx = (last.boundingBox.midX - first.boundingBox.midX) * width
    let dy = (last.boundingBox.midY - first.boundingBox.midY) * height
    if abs(dx) >= 2 * abs(dy) && abs(dx) > 5 { return dx > 0 ? 0 : 180 }
    if abs(dy) >= 2 * abs(dx) && abs(dy) > 5 { return dy > 0 ? 90 : 270 }
    return nil
}

func recognize(_ url: URL) throws -> [Fragment] {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["en-US"]
    request.usesLanguageCorrection = true
    let source = CGImageSourceCreateWithURL(url as CFURL, nil)
    let properties = source.flatMap {
        CGImageSourceCopyPropertiesAtIndex($0, 0, nil) as? [String: Any]
    }
    let orientation = (properties?[kCGImagePropertyOrientation as String] as? UInt32)
        .flatMap(CGImagePropertyOrientation.init(rawValue:)) ?? .up
    let width = (properties?[kCGImagePropertyPixelWidth as String] as? NSNumber)?.doubleValue ?? 0
    let height = (properties?[kCGImagePropertyPixelHeight as String] as? NSNumber)?.doubleValue ?? 0
    let swapsAxes = [.left, .right, .leftMirrored, .rightMirrored].contains(orientation)
    let handler: VNImageRequestHandler
    if orientation != .up {
        handler = VNImageRequestHandler(url: url, orientation: orientation, options: [:])
    } else {
        handler = VNImageRequestHandler(url: url, options: [:])
    }
    try handler.perform([request])

    return (request.results ?? []).compactMap { observation in
        guard let candidate = observation.topCandidates(1).first else { return nil }
        let box = observation.boundingBox
        return Fragment(
            text: candidate.string, confidence: candidate.confidence,
            x: box.minX, y: box.midY, height: box.height, width: box.width,
            readingRotation: readingRotation(candidate, width: swapsAxes ? height : width,
                                             height: swapsAxes ? width : height)
        )
    }
}

do {
    let pages = try CommandLine.arguments.dropFirst().map { path in
        try recognize(URL(fileURLWithPath: path))
    }
    let output = try JSONEncoder().encode(pages)
    FileHandle.standardOutput.write(output)
} catch {
    let message = "Vision OCR failed: \(error)\n"
    FileHandle.standardError.write(Data(message.utf8))
    exit(EXIT_FAILURE)
}
