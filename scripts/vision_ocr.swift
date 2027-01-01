// Offline fallback for Chinese plates when Tesseract lacks chi_sim.
import Foundation
import Vision

let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["zh-Hans", "en-US"]
request.usesLanguageCorrection = false
do {
    let image = FileHandle.standardInput.readDataToEndOfFile()
    try VNImageRequestHandler(data: image, options: [:]).perform([request])
    for observation in request.results ?? [] {
        if let candidate = observation.topCandidates(1).first {
            print(candidate.string)
        }
    }
} catch {
    FileHandle.standardError.write(Data(String(describing: error).utf8))
    exit(1)
}
