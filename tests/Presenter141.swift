import Foundation
import AppKit
import UniformTypeIdentifiers
import ImageIO

#if KEYCHAIN_TEST
@main @MainActor enum Presenter141 {
    static func generate(_ png:URL)throws{
        let w=2820,h=1920
        let c=CGContext(data:nil,width:w,height:h,bitsPerComponent:8,bytesPerRow:0,
            space:CGColorSpace(name:CGColorSpace.sRGB)!,bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
        c.clear(CGRect(x:0,y:0,width:w,height:h))
        c.setFillColor(red:0.3,green:0.5,blue:0.9,alpha:1)
        c.fillEllipse(in:CGRect(x:600,y:150,width:1620,height:1620))
        let dest=CGImageDestinationCreateWithURL(png as CFURL,UTType.png.identifier as CFString,1,nil)!
        CGImageDestinationAddImage(dest,c.makeImage()!,nil)
        precondition(CGImageDestinationFinalize(dest))
    }
    static func main() throws {
        let root=Package.home,fm=FileManager.default
        guard Package.env["ORYN_ISOLATED_PATH"]=="1",Package.env["ORYN_WORKSPACE"]==root.path,
              root.path.hasPrefix("/private/tmp/"),root.lastPathComponent=="root",
              (try fm.contentsOfDirectory(atPath:root.path)).isEmpty,
              Package.helpers.path.hasPrefix(root.deletingLastPathComponent().path+"/") else{exit(64)}
        let external=root.deletingLastPathComponent().appendingPathComponent("external")
        try fm.createDirectory(at:external,withIntermediateDirectories:true)
        let png=external.appendingPathComponent("rgba.png")
        try generate(png)
        for ext in ["webp","jpg"] {
            let tool=Process()
            tool.executableURL=Package.helpers.appendingPathComponent("ffmpeg")
            tool.arguments=["-v","error","-nostdin","-i",png.path,"-frames:v","1","-c:v",ext=="jpg" ? "mjpeg":"libwebp",
                            external.appendingPathComponent("rgba."+ext).path]
            try tool.run();tool.waitUntilExit()
            precondition(tool.terminationStatus==0)
        }
        let store=RecipeStore(root:root)
        var mapping=[String:String]()
        precondition(store.recipe["avatarModel"] as? String==Presenter.defaultModel)
        for (i,ext) in ["webp","png","jpg"].enumerated(){
            let url=external.appendingPathComponent("rgba."+ext)
            let before=try Presenter.decode(url,edge:128)
            if ext != "jpg"{precondition(![CGImageAlphaInfo.none,.noneSkipFirst,.noneSkipLast].contains(before.alphaInfo))}
            let copy=try Presenter.persist(url,root:root,channel:store.channelId)
            precondition(copy.path.hasPrefix(root.path+"/Presenters/"+store.channelId+"-") && copy.pathExtension=="jpg")
            let duplicate=try Presenter.persist(url,root:root,channel:store.channelId)
            precondition(duplicate==copy)
            try fm.removeItem(at:url)
            precondition(!fm.fileExists(atPath:url.path))
            let bytes=try Data(contentsOf:copy)
            precondition(bytes.count<=8_000_000 && bytes.starts(with:[255,216,255]))
            precondition(bytes.range(of:Data([255,192])) != nil && bytes.range(of:Data([255,194]))==nil)
            let info=CGImageSourceCreateWithData(bytes as CFData,nil)!
            let image=CGImageSourceCreateImageAtIndex(info,0,nil)!
            precondition(max(image.width,image.height)==2048 && image.colorSpace?.model == .rgb && image.bitsPerComponent==8)
            precondition([CGImageAlphaInfo.none,.noneSkipLast,.noneSkipFirst].contains(image.alphaInfo))
            if ext != "jpg"{
                var pixel=[UInt8](repeating:0,count:4)
                let c=CGContext(data:&pixel,width:1,height:1,bitsPerComponent:8,bytesPerRow:4,space:CGColorSpace(name:CGColorSpace.sRGB)!,
                                bitmapInfo:CGImageAlphaInfo.noneSkipLast.rawValue)!
                c.draw(image,in:CGRect(x:0,y:0,width:image.width,height:image.height))
                precondition(pixel.prefix(3).allSatisfy{(235...249).contains($0)})
            }
            store.draft.presenter=copy.path;store.draft.avatarModel=Presenter.presets[i].0
            precondition(store.save())
            let read=RecipeStore(root:root)
            precondition(read.recipe["presenter"] as? String==copy.path && read.recipe["avatarModel"] as? String==Presenter.presets[i].0)
            mapping[ext]=copy.path
            print("PASS",ext,"RGB JPEG baseline",image.width,image.height,bytes.count,"bytes, source removed")
        }
        let file=external.appendingPathComponent("bad.png")
        try Data("invalid".utf8).write(to:file)
        precondition((try? Presenter.persist(file,root:root,channel:store.channelId))==nil)
        let handle=try FileHandle(forWritingTo:file)
        try handle.truncate(atOffset:24_000_001);try handle.close()
        precondition((try? Presenter.persist(file,root:root,channel:store.channelId))==nil)
        let link=external.appendingPathComponent("link.png")
        let valid=URL(fileURLWithPath:mapping["png"]!)
        try fm.createSymbolicLink(at:link,withDestinationURL:valid)
        precondition((try? Presenter.persist(link,root:root,channel:store.channelId))==nil)
        precondition((try? Presenter.persist(valid,root:root,channel:"../bad"))==nil)
        let denied=external.appendingPathComponent("Hourglass Studio")
        try fm.createDirectory(at:denied,withIntermediateDirectories:true)
        let legacy=denied.appendingPathComponent("mock.jpg")
        try fm.copyItem(at:valid,to:legacy)
        precondition((try? Presenter.persist(legacy,root:root,channel:store.channelId))==nil)
        let redirected=external.appendingPathComponent("Presenters")
        try fm.createSymbolicLink(at:redirected,withDestinationURL:denied)
        precondition((try? Presenter.persist(valid,root:external,channel:store.channelId))==nil)
        let catalog=root.appendingPathComponent("Catalogs")
        try fm.createDirectory(at:catalog,withIntermediateDirectories:true)
        let account=catalog.appendingPathComponent("elevenlabs-account.json")
        let metadata=["avatarModels":["remote/new:avatar",Presenter.defaultModel,"bad name","remote/new:avatar"]]
        try JSONSerialization.data(withJSONObject:metadata).write(to:account)
        let models=Presenter.models(Presenter.catalogModels(in:root))
        precondition(models.count==4 && models.last?.0=="remote/new:avatar")
        store.draft.avatarModel="remote/new:avatar"
        precondition(store.save())
        store.draft.avatarModel=String(repeating:"a",count:121)
        precondition(store.validation != nil)
        try JSONSerialization.data(withJSONObject:mapping,options:[.sortedKeys,.prettyPrinted]).write(to:root.appendingPathComponent("presenter-map.json"))
        print("PASS custom, discovered and preset models, 24 MB guard, invalid, symlink, legacy and traversal rejection")
    }
}
#endif
