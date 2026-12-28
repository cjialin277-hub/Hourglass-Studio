import Foundation
import Darwin

// Foundation may strip /private when a path starts to exist. SQLite always uses
// the physical spelling. Normalize only the verified, system-owned aliases.
enum WorkspacePath {
    static func normalized(_ raw:String)->URL {
        let alias=["/tmp","/var"].first{prefix in
            guard raw.hasPrefix(prefix+"/") || raw==prefix,
                  let link=try? FileManager.default.destinationOfSymbolicLink(atPath:prefix) else{return false}
            return link=="private"+prefix || link=="/private"+prefix
        }
        let absolute=alias == nil ? raw : "/private"+raw
        return URL(fileURLWithPath:absolute)
    }
    static func resolved(_ url:URL)->URL {
        // realpath needs an existing path. Resolve the parent of a new file.
        var current=url, tail=[String]()
        while true{
            if let ptr=Darwin.realpath(current.path,nil){
                defer{free(ptr)}
                let base=URL(fileURLWithPath:String(cString:ptr))
                return tail.reversed().reduce(base){$0.appendingPathComponent($1)}
            }
            if current.path=="/" || current.path.isEmpty {return url}
            tail.append(current.lastPathComponent)
            current=current.deletingLastPathComponent()
        }
    }
}
