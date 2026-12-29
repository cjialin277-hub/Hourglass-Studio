import SwiftUI
import AppKit
import CryptoKit
import ImageIO
import UniformTypeIdentifiers
import Darwin

enum Presenter {
    static let defaultModel="heygen-avatar6"
    static let presets=[(defaultModel,"HeyGen Avatar 6 · 1080p 标准"),
                        ("heygen-avatar6-turbo","HeyGen Avatar 6 Turbo · 快速"),
                        ("eleven_lipsync_v1","Eleven Lipsync v1")]
    static func validModel(_ name:String)->Bool {
        name.range(of:#"^[A-Za-z0-9_.:/-]{1,120}\z"#,options:.regularExpression) != nil
    }
    static func models(_ more:[String])->[(String,String)]{
        var result=presets
        for name in more.prefix(128) where validModel(name) && !result.contains(where:{$0.0==name}) {
            result.append((name,name))
        }
        return result
    }
    static func catalogModels(in root:URL)->[String] {
        let url=root.appendingPathComponent("Catalogs/elevenlabs-account.json")
        guard safe(url),let bytes=try? url.resourceValues(forKeys:[.fileSizeKey]).fileSize,bytes<=256*1024,
              let data=try? ProfileBook.read(url),let record=try? JSONSerialization.jsonObject(with:data) as? JSON else{return []}
        return record["avatarModels"] as? [String] ?? []
    }
    private static let unavailable=Direct.Failure(info:"请使用可读取的 JPEG、PNG 或 WebP 静态照片，文件不超过 24 MB。")
    private static let unsafe=Direct.Failure(info:"请在旧工作区之外选择常规照片，不能使用链接。")
    private static func safe(_ url:URL)->Bool {
        url.isFileURL && !url.pathComponents.contains(where:{$0.lowercased()=="hourglass studio"})
            && WorkspacePath.resolved(url).path==url.path
    }
    static func decode(_ source:URL,edge:Int)throws->CGImage{
        let url=WorkspacePath.normalized(source.path)
        guard source.isFileURL,safe(url) else{throw unsafe}
        let fd=open(url.path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK)
        guard fd>=0 else{throw unavailable}
        let file=FileHandle(fileDescriptor:fd,closeOnDealloc:true)
        defer{try? file.close()}
        var info=stat()
        guard fstat(fd,&info)==0,(info.st_mode & S_IFMT)==S_IFREG,(1...24_000_000).contains(info.st_size),
              let data=try file.read(upToCount:24_000_001),data.count==Int(info.st_size),
              let stream=CGImageSourceCreateWithData(data as CFData,nil),CGImageSourceGetCount(stream)==1,
              let type=CGImageSourceGetType(stream),[UTType.jpeg.identifier,UTType.png.identifier,UTType.webP.identifier].contains(type as String),
              let props=CGImageSourceCopyPropertiesAtIndex(stream,0,nil) as? [CFString:Any],
              let width=props[kCGImagePropertyPixelWidth] as? Int,let height=props[kCGImagePropertyPixelHeight] as? Int,
              width>0,height>0,width<=100_000_000/height else{throw unavailable}
        let options:[CFString:Any]=[kCGImageSourceCreateThumbnailFromImageAlways:true,
            kCGImageSourceCreateThumbnailWithTransform:true,kCGImageSourceThumbnailMaxPixelSize:edge,
            kCGImageSourceShouldCacheImmediately:true]
        guard let image=CGImageSourceCreateThumbnailAtIndex(stream,0,options as CFDictionary),
              CGImageSourceGetStatusAtIndex(stream,0) == .statusComplete else{throw unavailable}
        return image
    }
    // Redraw in sRGB with an opaque matte. Source metadata and private EXIF GPS tags never follow the picture.
    static func jpeg(_ source:URL)throws->Data{
        let image=try decode(source,edge:2048)
        let w=image.width,h=image.height
        guard max(w,h)<=2048,let space=CGColorSpace(name:CGColorSpace.sRGB),
              let context=CGContext(data:nil,width:w,height:h,bitsPerComponent:8,bytesPerRow:0,
                                    space:space,bitmapInfo:CGImageAlphaInfo.noneSkipLast.rawValue) else{throw unavailable}
        let frame=CGRect(x:0,y:0,width:w,height:h)
        context.setFillColor(red:0.95,green:0.95,blue:0.95,alpha:1)
        context.fill(frame)
        context.draw(image,in:frame)
        guard let rgb=context.makeImage() else{throw unavailable}
        for quality in [0.92,0.81,0.68]{
            let result=NSMutableData()
            guard let writer=CGImageDestinationCreateWithData(result,UTType.jpeg.identifier as CFString,1,nil) else{throw unavailable}
            let options:[CFString:Any]=[kCGImageDestinationLossyCompressionQuality:quality,
                kCGImagePropertyJFIFDictionary:[kCGImagePropertyJFIFIsProgressive:false]]
            CGImageDestinationAddImage(writer,rgb,options as CFDictionary)
            guard CGImageDestinationFinalize(writer) else{throw unavailable}
            let data=result as Data
            if data.count<=8_000_000 && data.starts(with:[0xff,0xd8,0xff]) && data.range(of:Data([0xff,0xc0])) != nil{return data}
        }
        throw Direct.Failure(info:"照片转换后未能满足 JPEG 限制，请换一张较小的照片。")
    }
    static func persist(_ source:URL,root:URL,channel:String)throws->URL {
        let folder=root.appendingPathComponent("Presenters",isDirectory:true)
        guard safe(folder),channel.range(of:#"^[A-Za-z0-9_-]{1,128}\z"#,options:.regularExpression) != nil else{throw unsafe}
        let data=try jpeg(source)
        let hash=SHA256.hash(data:data).prefix(10).map{String(format:"%02x",$0)}.joined()
        let target=folder.appendingPathComponent(channel+"-"+hash+".jpg")
        try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
        guard safe(target),(try? FileManager.default.destinationOfSymbolicLink(atPath:target.path))==nil else{throw unsafe}
        try data.write(to:target,options:.atomic)
        return target
    }
}

private final class AvatarOptions:ObservableObject {
    @Published var manual=false
    @Published var image:CGImage?
    @Published var catalog=[String]()
}

struct PresenterPreview:View {
    let path:String
    @StateObject private var options=AvatarOptions()
    var body:some View {
        Group{
            if let thumb=options.image {
                Image(decorative:thumb,scale:2).resizable().scaledToFill()
            }else{Image(systemName:"person.crop.square.dashed").foregroundStyle(muted)}
        }.frame(width:38,height:38).clipShape(RoundedRectangle(cornerRadius:7))
            .task(id:path){
                options.image=nil
                guard path.hasPrefix("/") else{return}
                let url=URL(fileURLWithPath:path)
                let image=await Task.detached(priority:.utility){try? Presenter.decode(url,edge:120)}.value
                if !Task.isCancelled {options.image=image}
            }
    }
}

struct AvatarSelection:View {
    @Binding var model:String
    var inherited:String?=nil
    @ObservedObject private var link=ElevenConnection.shared
    @StateObject private var options=AvatarOptions()
    private var models:[(String,String)] {Presenter.models(link.account["avatarModels"] as? [String] ?? options.catalog)}
    private var fallback:String {inherited.flatMap{$0.isEmpty ? nil:$0} ?? Presenter.defaultModel}
    private var title:String {
        if options.manual{return "自定义模型 ID"}
        let active=model.isEmpty ? fallback:model
        let label=models.first{$0.0==active}?.1 ?? active
        return model.isEmpty ? (inherited==nil ? "默认 · ":"配方 · ")+label:label
    }
    var body:some View{
        VStack(alignment:.leading,spacing:6){
            HStack{
                Text("数字人模型").font(.caption)
                Menu{
                    Button((inherited==nil ? "使用默认":"沿用配方")+" · "+fallback){model="";options.manual=false}
                    ForEach(models,id:\.0){item in
                        Button(item.0==item.1 ? item.1:item.1+" ("+item.0+")"){model=item.0;options.manual=false}
                    }
                    Button("自定义模型 ID…"){options.manual=true}
                }label:{Text(title).lineLimit(1)}
            }
            if options.manual || (!model.isEmpty && !models.contains(where:{$0.0==model})){
                TextField("自定义数字人模型 ID",text:$model).accessibilityLabel("自定义数字人模型 ID")
            }
        }.onAppear{options.catalog=Presenter.catalogModels(in:Package.home)}
            .onChange(of:link.linked){_,_ in options.catalog=Presenter.catalogModels(in:Package.home)}
    }
}
