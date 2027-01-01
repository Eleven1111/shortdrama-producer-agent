// Read only the selected shot's decoded frames. No biometric identity matching.
import Foundation
import Vision

let folder = URL(fileURLWithPath: CommandLine.arguments[1])
let size = CGSize(width: Int(CommandLine.arguments[2])!, height: Int(CommandLine.arguments[3])!)
let frames = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
    .filter { $0.pathExtension == "png" }.sorted { $0.lastPathComponent < $1.lastPathComponent }
for frame in frames {
    try autoreleasepool {
        let request = VNDetectFaceLandmarksRequest()
        try VNImageRequestHandler(url: frame, options: [:]).perform([request])
        var observations = [[String: Double]]()
        for face in request.results ?? [] {
            guard let inner = face.landmarks?.innerLips, let outer = face.landmarks?.outerLips,
                  inner.pointCount >= 6, outer.pointCount >= 6 else { continue }
            let p = inner.pointsInImage(imageSize: size)
            let q = outer.pointsInImage(imageSize: size)
            let left = q[0], right = q[q.count / 2]
            let dx = right.x - left.x, dy = right.y - left.y
            let width = hypot(dx, dy)
            guard width > 0 else { continue }
            // Project the inner lip distance onto the normal of the mouth axis.
            let upper = p[1], lower = p[p.count - 2]
            let gap = abs((upper.x - lower.x) * dy - (upper.y - lower.y) * dx) / width
            observations.append(["x": (left.x + right.x) / 2, "y": size.height - (left.y + right.y) / 2,
                                 "width": width, "gap": gap, "confidence": Double(face.confidence)])
        }
        print(String(decoding: try JSONSerialization.data(withJSONObject: observations), as: UTF8.self))
    }
}
