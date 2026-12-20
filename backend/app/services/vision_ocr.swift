import Foundation
import ImageIO
import Vision

struct Fragment: Encodable {
    let text: String
    let x: Double
    let y: Double
    let height: Double
    let width: Double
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
        .flatMap(CGImagePropertyOrientation.init(rawValue:))
    let handler: VNImageRequestHandler
    if let orientation, orientation != .up {
        handler = VNImageRequestHandler(url: url, orientation: orientation, options: [:])
    } else {
        handler = VNImageRequestHandler(url: url, options: [:])
    }
    try handler.perform([request])

    return (request.results ?? []).compactMap { observation in
        guard let text = observation.topCandidates(1).first?.string else { return nil }
        let box = observation.boundingBox
        return Fragment(text: text, x: box.minX, y: box.midY, height: box.height, width: box.width)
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
