#if ORYN_MEDIA_PROBE
import Foundation
import CoreGraphics
import ImageIO
import Vision
import Speech

// This executable only reads fixed, anonymous frame names in the job's private
// temporary directory. Coordinates returned to Python use a top-left origin.
private typealias Object = [String: Any]
private enum Failure: Error { case invalid }
private func local(_ filename: String, limit: Int) throws -> URL {
    let url = URL(fileURLWithPath: FileManager.default.currentDirectoryPath).appendingPathComponent(filename)
    let meta = try url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey])
    guard meta.isRegularFile == true, meta.isSymbolicLink == false,
          let size = meta.fileSize, (1...limit).contains(size) else { throw Failure.invalid }
    return url
}
private func frame(_ index: Int) throws -> CGImage {
    guard (0..<64).contains(index) else { throw Failure.invalid }
    let url = try local(String(format:"f%03d.jpg", index), limit: 6*1024*1024)
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
          let info = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString:Any],
          let w = info[kCGImagePropertyPixelWidth] as? Int, let h = info[kCGImagePropertyPixelHeight] as? Int,
          (1...1280).contains(w), (1...1280).contains(h),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { throw Failure.invalid }
    return image
}
private func rounded(_ d: Double) -> Double { (d * 10000).rounded()/10000 }
private func rectangle(_ r: CGRect, _ confidence: VNConfidence) -> Object {
    let box = r.intersection(CGRect(x:0,y:0,width:1,height:1))
    let x = box.isNull ? CGRect.zero : box
    return ["box":[rounded(x.minX),rounded(1-x.maxY),rounded(x.width),rounded(x.height)],
            "confidence":rounded(Double(confidence))]
}

// State is local to one analysis job. When a model fails to initialize,
// keep measuring geometry and do not repeatedly reload the broken model.
private struct TextProbe {
    var accurate = true
    mutating func measure(_ image: CGImage) -> ([Object]?, Bool) {
        if accurate {
            let text = VNRecognizeTextRequest()
            text.recognitionLevel = .accurate
            text.recognitionLanguages = ["zh-Hans","en-US"]
            text.usesLanguageCorrection = false
            text.minimumTextHeight = 0.022
            do {
                try VNImageRequestHandler(cgImage:image).perform([text])
                return (rows(text),false)
            } catch { accurate = false }
        }
        let fast = VNRecognizeTextRequest()
        fast.recognitionLevel = .fast
        fast.usesLanguageCorrection = false
        fast.minimumTextHeight = 0.022
        if (try? VNImageRequestHandler(cgImage:image).perform([fast])) != nil,
           let hits=fast.results, !hits.isEmpty { return (rows(fast),true) }
        // Fast recognition alone can miss Chinese. Only return geometry
        // actually observed. An empty fallback is unknown, never “no text”.
        let detector = VNDetectTextRectanglesRequest()
        detector.reportCharacterBoxes = true
        if (try? VNImageRequestHandler(cgImage:image).perform([detector])) != nil,
           let hits=detector.results, !hits.isEmpty {
            return (hits.prefix(24).map { item($0.boundingBox,$0.confidence,$0.characterBoxes?.count ?? 0) },true)
        }
        return (nil,true)
    }
    private func rows(_ request: VNRecognizeTextRequest) -> [Object] {
        (request.results ?? []).prefix(24).map { ob in
            let candidate = ob.topCandidates(1).first
            return item(ob.boundingBox,candidate?.confidence ?? ob.confidence,candidate?.string.count ?? 0)
        }
    }
    private func item(_ r: CGRect,_ confidence:VNConfidence,_ count:Int) -> Object {
        var result = rectangle(r,confidence)
        result["chars"] = count
        result["region"] = r.midY < 0.22 ? "bottom" : r.midY > 0.76 ? "top" : r.midX < 0.34 ? "left" : "inline"
        return result
    }
}

private func measure(_ image: CGImage, key: Bool, text:inout TextProbe) -> Object {
    let request = VNImageRequestHandler(cgImage: image)
    var result = Object()
    let (boxes,partial) = text.measure(image)
    if let boxes { result["text"] = boxes }
    if partial { result["partialText"] = true }
    let faces = VNDetectFaceRectanglesRequest()
    if (try? request.perform([faces])) != nil {
        result["faces"] = (faces.results ?? []).prefix(16).map {
            rectangle($0.boundingBox, $0.confidence)
        }
    }
    if key {
        let saliency = VNGenerateAttentionBasedSaliencyImageRequest()
        if (try? request.perform([saliency])) != nil, let observations = saliency.results?.first?.salientObjects,
           let subject = observations.max(by: {$0.confidence < $1.confidence}) {
            result["subject"] = rectangle(subject.boundingBox,subject.confidence)
        }
    }
    return result
}

private func gray(_ cg: CGImage, _ w: Int, _ h: Int) -> [UInt8] {
    var data = [UInt8](repeating:0, count:w*h)
    data.withUnsafeMutableBytes { buffer in
        let renderer = CGContext(data:buffer.baseAddress,width:w,height:h,bitsPerComponent:8,
                                 bytesPerRow:w,space:CGColorSpaceCreateDeviceGray(),
                                 bitmapInfo: CGImageAlphaInfo.none.rawValue)
        renderer?.interpolationQuality = .medium
        renderer?.draw(cg,in:CGRect(x:0,y:0,width:w,height:h))
    }
    return data
}

// Vision's translation request cannot measure scale. Register a second bounded
// translation+scale model against luminance features. Only accept zoom if it
// reduces the residual compared to the best translation alone.
private func registration(_ a: CGImage, _ b: CGImage) -> Object {
    let unknown: Object = ["camera":"unknown","confidence":0]
    guard a.width == b.width, a.height == b.height else { return unknown }
    let factor = 192.0/Double(max(a.width,a.height))
    let w = Int(Double(a.width)*factor), h = Int(Double(a.height)*factor)
    guard min(w,h) >= 56 else { return unknown }
    let f = gray(a,w,h), g = gray(b,w,h)
    let cx = Double(w-1)*0.5, cy = Double(h-1)*0.5
    var points = [(Double,Double,Int)]()
    for y in stride(from: 9, through:h-10, by:6) {
        for x in stride(from:9,through:w-10,by:6) {
            let i = y*w+x
            let contrast = abs(Int(f[i-2])-Int(f[i+2])) + abs(Int(f[i-2*w])-Int(f[i+2*w]))
            if contrast >= 6 || (x+y)%18==0 { points.append((Double(x)-cx,Double(y)-cy,Int(f[i]))) }
        }
    }
    guard points.count >= 16, let high=f.max(), let low=f.min(), high-low >= 12 else { return unknown }
    func error(_ dx: Double, _ dy: Double, _ scale: Double) -> Double {
        var sum=0, seen=0
        for (x,y,v) in points {
            let ix = Int((x*scale+cx+dx).rounded()), iy = Int((y*scale+cy+dy).rounded())
            if ix<0 || ix>=w || iy<0 || iy>=h { continue }
            sum += min(52,abs(Int(g[iy*w+ix])-v))
            seen += 1
        }
        return 4*seen < 3*points.count ? 1000 : Double(sum)/Double(seen)
    }
    var dx=0.0, dy=0.0, scale=1.0
    let still=error(0,0,1)
    var best=still
    func attempt(_ x:Double, _ y:Double, _ z:Double) {
        let value=error(x,y,z)
        if value < best { dx=x; dy=y; scale=z; best=value }
    }
    let translation = VNTranslationalImageRegistrationRequest(targetedCGImage:a,options:[:])
    if (try? VNImageRequestHandler(cgImage:b).perform([translation])) != nil,
        let t = translation.results?.first?.alignmentTransform, t.tx.isFinite, t.ty.isFinite {
        let tx=t.tx*factor, ty=t.ty*factor
        if abs(tx)<Double(w) && abs(ty)<Double(h) {
            for x in [tx,-tx] { for y in [ty,-ty] { attempt(x,y,1) } }
        }
    }
    if still>0.6 {
        for x in stride(from:-18.0,through:18.0,by:2) {
            for y in stride(from:-18.0,through:18.0,by:2) { attempt(x,y,1) }
        }
        let tx=dx, ty=dy
        for x in -2...2 { for y in -2...2 { attempt(tx+Double(x),ty+Double(y),1) } }
        let translationOnly=(dx,dy,best)
        for k in -6...6 where k != 0 {
            for x in -3...3 { for y in -3...3 { attempt(Double(x)*2,Double(y)*2,1+Double(k)*0.035) } }
        }
        let bx=dx, by=dy, bz=scale
        for k in -3...3 { for x in -1...1 { for y in -1...1 {
            attempt(bx+Double(x),by+Double(y),bz+Double(k)*0.006)
        } } }
        if best >= translationOnly.2*0.84 { (dx,dy,best)=translationOnly;scale=1 }
    }
    let distance = hypot(dx,dy)
    let camera: String
    if still<1.1 || (best<3 && distance<=1 && abs(scale-1)<0.018) { camera="static" }
    else if best>24 || best>still*0.79 { camera="unknown" }
    else if abs(scale-1)>=0.018 { camera="zoom" }
    else if abs(dx) >= 1.15*abs(dy) { camera="pan" }
    else if abs(dy) >= 1.15*abs(dx) { camera="tilt" }
    else { camera="unknown" }
    return ["camera":camera,"offset":[rounded(dx/Double(w)),rounded(dy/Double(h))],
            "scale":rounded(scale),"confidence":rounded(camera=="unknown" ? 0 : max(0,1-best/32))]
}

private func speech(_ url: URL) -> [[String:Any]]? {
    guard SFSpeechRecognizer.authorizationStatus() == .authorized,
          let recognizer = SFSpeechRecognizer(locale:Locale(identifier:"zh-CN")),
          recognizer.supportsOnDeviceRecognition, recognizer.isAvailable else { return nil }
    let request = SFSpeechURLRecognitionRequest(url:url)
    request.requiresOnDeviceRecognition = true
    request.shouldReportPartialResults = false
    recognizer.queue = .main
    var finished = false, segments: [SFTranscriptionSegment]?
    let task = recognizer.recognitionTask(with:request) { result,error in
        if result?.isFinal == true { segments=result?.bestTranscription.segments; finished=true }
        if error != nil { finished=true }
    }
    let deadline=Date().addingTimeInterval(20)
    while !finished && deadline.timeIntervalSinceNow>0 { RunLoop.main.run(until:Date().addingTimeInterval(0.05)) }
    task.cancel()
    return segments?.prefix(1500).map { ["start":$0.timestamp,"length":$0.duration,"word":String($0.substring.prefix(100))] }
}

@main private struct Probe {
    static func main() {
        do {
            let raw = FileHandle.standardInput.readDataToEndOfFile()
            guard raw.count <= 16384, let input = try JSONSerialization.jsonObject(with:raw) as? Object else {throw Failure.invalid}
            var output=Object()
            if input["transcribe"] as? Bool == true {
                if let rows = speech(try local("speech.wav",limit:6*1024*1024)) { output["words"] = rows }
            } else {
                guard let count = input["groups"] as? Int,(1...12).contains(count) else {throw Failure.invalid}
                var shots=[Object]()
                var text=TextProbe()
                for i in 0..<count {
                    try autoreleasepool {
                        let images = try (0..<4).map { try frame(i*4+$0) }
                        let observations = images.enumerated().map { measure($0.element,key:$0.offset==2,text:&text) }
                        let motion=(0..<3).map {registration(images[$0],images[$0+1])}
                        shots.append(["observations":observations,"motion":motion])
                    }
                }
                output["shots"]=shots
            }
            FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:output))
        } catch {
            FileHandle.standardError.write(Data("无法完成离线画面分析\n".utf8))
            exit(1)
        }
    }
}
#endif
