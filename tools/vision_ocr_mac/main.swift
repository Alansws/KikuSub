// kikusub-vision-ocr —— 批量 Apple Vision 文字识别（无窗口、纯后台）。
//
// 只依赖 Foundation / Vision / ImageIO / CoreGraphics：
// **刻意不 import AppKit** —— 一旦链上 AppKit，进程在 macOS 上会被当成 GUI app，
// 可能抢焦点 / 进 Dock。这个工具由 sidecar 在后台同步调用，必须零界面副作用
// （见仓库 AGENTS.md「无窗口铁律」）。
//
// 用法：
//   kikusub-vision-ocr --dir <frames_dir> [--level accurate|fast]
//                      [--langs ja-JP,zh-Hans,en-US] [--concurrency 4]
//                      [--min-confidence 0.25]
//
// 输出（stdout，单个 JSON 对象；坐标为归一化、左下原点、y 向上，与 Vision 一致）：
//   {"engine":"apple_vision","frames":[{"file":"f_0001.jpg","blocks":[
//     {"text":"…","confidence":0.91,"x":0.14,"y":0.50,"w":0.72,"h":0.10}]}]}
//
// 失败一律走 stderr + 非零退出码，stdout 保持纯净（Python 侧直接 json.loads）。

import CoreGraphics
import Foundation
import ImageIO
import Vision

struct Options {
    var dir: String = ""
    var level: String = "accurate"
    var langs: [String] = ["ja-JP", "zh-Hans", "en-US"]
    var concurrency: Int = 4
    var minConfidence: Double = 0.25
}

func printUsage() {
    let usage = """
    kikusub-vision-ocr —— 批量 Apple Vision 文字识别

    用法：
      kikusub-vision-ocr --dir <frames_dir> [--level accurate|fast]
                         [--langs ja-JP,zh-Hans,en-US] [--concurrency 4]
                         [--min-confidence 0.25]

    输出：stdout 上单个 JSON 对象 {"engine":"apple_vision","frames":[...]}
    """
    print(usage)
}

func parseOptions(_ argv: [String]) -> Options? {
    var opts = Options()
    var i = 1
    while i < argv.count {
        let key = argv[i]
        func value() -> String? {
            guard i + 1 < argv.count else { return nil }
            i += 1
            return argv[i]
        }
        switch key {
        case "-h", "--help":
            return nil
        case "--dir":
            guard let v = value() else { return nil }
            opts.dir = v
        case "--level":
            guard let v = value() else { return nil }
            opts.level = v.lowercased() == "fast" ? "fast" : "accurate"
        case "--langs":
            guard let v = value() else { return nil }
            let parsed = v.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }
                .filter { !$0.isEmpty }
            if !parsed.isEmpty { opts.langs = parsed }
        case "--concurrency":
            guard let v = value(), let n = Int(v) else { return nil }
            opts.concurrency = max(1, min(16, n))
        case "--min-confidence":
            guard let v = value(), let d = Double(v) else { return nil }
            opts.minConfidence = max(0.0, min(1.0, d))
        default:
            return nil
        }
        i += 1
    }
    return opts.dir.isEmpty ? nil : opts
}

func listFrames(_ dir: String) -> [String] {
    let fm = FileManager.default
    guard let entries = try? fm.contentsOfDirectory(atPath: dir) else { return [] }
    return entries
        .filter { name in
            let lower = name.lowercased()
            return lower.hasSuffix(".jpg") || lower.hasSuffix(".jpeg") || lower.hasSuffix(".png")
        }
        .sorted()
}

struct BlockOut {
    let text: String
    let confidence: Double
    let x: Double
    let y: Double
    let w: Double
    let h: Double
}

func recognize(_ path: String, opts: Options) -> [BlockOut] {
    let url = URL(fileURLWithPath: path)
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil),
          let image = CGImageSourceCreateImageAtIndex(src, 0, nil)
    else { return [] }

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = opts.level == "fast" ? .fast : .accurate
    request.recognitionLanguages = opts.langs
    request.usesLanguageCorrection = true

    let handler = VNImageRequestHandler(cgImage: image, options: [:])
    do {
        try handler.perform([request])
    } catch {
        return []
    }

    guard let observations = request.results else { return [] }
    var out: [BlockOut] = []
    for obs in observations {
        guard let candidate = obs.topCandidates(1).first else { continue }
        let text = candidate.string.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty { continue }
        let conf = Double(candidate.confidence)
        if conf < opts.minConfidence { continue }
        // boundingBox 已是归一化 + 左下原点；直接透传，不做翻转（见文件头说明）。
        let box = obs.boundingBox
        out.append(
            BlockOut(
                text: text,
                confidence: conf,
                x: Double(box.origin.x),
                y: Double(box.origin.y),
                w: Double(box.size.width),
                h: Double(box.size.height)
            )
        )
    }
    return out
}

func jsonEscape(_ raw: String) -> String {
    var out = ""
    out.reserveCapacity(raw.count + 8)
    for ch in raw.unicodeScalars {
        switch ch {
        case "\"": out += "\\\""
        case "\\": out += "\\\\"
        case "\n": out += "\\n"
        case "\r": out += "\\r"
        case "\t": out += "\\t"
        default:
            if ch.value < 0x20 {
                out += String(format: "\\u%04x", ch.value)
            } else {
                out.unicodeScalars.append(ch)
            }
        }
    }
    return out
}

func fmt(_ v: Double) -> String {
    String(format: "%.4f", v)
}

// MARK: - main

let argv = CommandLine.arguments
guard let opts = parseOptions(argv) else {
    printUsage()
    exit(argv.count > 1 && (argv[1] == "-h" || argv[1] == "--help") ? 0 : 2)
}

var isDir: ObjCBool = false
guard FileManager.default.fileExists(atPath: opts.dir, isDirectory: &isDir), isDir.boolValue else {
    FileHandle.standardError.write("帧目录不存在：\(opts.dir)\n".data(using: .utf8)!)
    exit(3)
}

let files = listFrames(opts.dir)
if files.isEmpty {
    // 空目录不是错误：区间内可能一帧都没抽到（极短选区）。给合法空 JSON。
    print("{\"engine\":\"apple_vision\",\"frames\":[]}")
    exit(0)
}

var results = [[BlockOut]](repeating: [], count: files.count)
let lock = NSLock()

// concurrentPerform 的迭代次数必须是确定值，这里按索引并发；结果写回独立槽位，
// 只有 NSLock 保护的可变数组之外没有共享状态，因此无需额外同步。
DispatchQueue.concurrentPerform(iterations: files.count) { idx in
    let path = (opts.dir as NSString).appendingPathComponent(files[idx])
    let blocks = recognize(path, opts: opts)
    lock.lock()
    results[idx] = blocks
    lock.unlock()
}

var chunks: [String] = []
chunks.reserveCapacity(files.count)
for (idx, name) in files.enumerated() {
    var blockChunks: [String] = []
    for b in results[idx] {
        blockChunks.append(
            "{\"text\":\"\(jsonEscape(b.text))\",\"confidence\":\(fmt(b.confidence)),"
                + "\"x\":\(fmt(b.x)),\"y\":\(fmt(b.y)),\"w\":\(fmt(b.w)),\"h\":\(fmt(b.h))}"
        )
    }
    chunks.append("{\"file\":\"\(jsonEscape(name))\",\"blocks\":[\(blockChunks.joined(separator: ","))]}")
}

print("{\"engine\":\"apple_vision\",\"frames\":[\(chunks.joined(separator: ","))]}")
