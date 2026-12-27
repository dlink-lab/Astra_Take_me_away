"""生成并验证 Windows 计分资源。只在开发及构建时运行。"""

from pathlib import Path
import argparse
import base64
import hashlib
import io
import json
import random
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen

repo = Path(__file__).resolve().parents[1]
out = repo / "dubias/runtime"
# 仅取固定版本中参与计分和解析的文件，不执行 npm 安装脚本。
EXPECTED = {
    "bin/fpd-gbqws3kn.js": "7678343da99eafa2a3b8e867de9f3c9ee8dd1fcac9df051cea7f6d18f4adc5c7",
    "bin/fpd-r7exp63t.js": "0f030c27d1857e0fa9dfe3da82af2463cad761a8118cc991ab72a12e964ee3c8",
    "bin/fpd-hyeq2036.js": "c637aa8874a88c6b2fb571475d48716fbd024932b9186f02ba75ba673f3b2308",
    "bin/fpd-5j832bm0.js": "75f5994da43199a0c7f562ecbeab564f3ebfadd5765f89711e85a36bfdc494d7",
    "bin/detect-wa9brpmf.js": "82c6e96637eaa32a1cf978223ca3fa06a25e7679f0b088bc558d39be31b41fe3",
    "data/unified_bank.json": "6e5a91bab5a89659189a2e7390ad13845879dc15faf04311cbc46904029b7217",
    "data/shared_detector.bin": "3910a6041914fdcee18b55bbd7e210a1d59164087365d81e934023549a8b0a82",
}


def source(path):
    if not path:
        path = work / "lmfpd"
        item = json.loads((repo / "dubias/package-lock.json").read_text("utf8"))["packages"][
            "node_modules/lmfpd"
        ]
        with urlopen(item["resolved"], timeout=60) as response:
            data = response.read()
        if "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode() != item["integrity"]:
            raise ValueError("lmfpd package integrity")
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for name in EXPECTED:
                p = path / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(tar.extractfile("package/" + name).read())
        subprocess.run(["git", "apply", str(repo / "dubias/lmfpd-codex.patch")], cwd=path, check=True)
    for name, h in EXPECTED.items():
        if (
            hashlib.sha256(
                (path / name).read_text("utf8").encode()
                if name.endswith(".js")
                else (path / name).read_bytes()
            ).hexdigest()
            != h
        ):
            raise ValueError("Unexpected lmfpd source: " + name)
    return path


def compile_rank(wasm):
    # 固定转换器与编译器，禁止 fast-math 改变距离累加顺序。
    w = args.wabt.resolve()
    cc = args.zig.resolve()
    converter = w / "bin/wasm2c.exe"
    for tool, flag, version in [(cc, "version", "0.14.1"), (converter, "--version", "1.0.42")]:
        if subprocess.check_output([tool, flag], text=True).strip() != version:
            raise ValueError(f"Expected {tool.name} {version}")
    rt = w / "share/wabt/wasm2c"
    (work / "rerank.wasm").write_bytes(wasm)
    subprocess.run([converter, "rerank.wasm", "-n", "rk", "-o", "rk.c"], cwd=work, check=True)
    subprocess.run(
        [
            cc,
            "cc",
            "-O3",
            "-shared",
            "-s",
            "-ffp-contract=off",
            "-DWASM_RT_USE_MMAP=0",
            "-DWASM_RT_MEMCHECK_BOUNDS_CHECK=1",
            "-I.",
            "-I" + str(w / "include"),
            "-I" + str(rt),
            "rk.c",
            repo / "dubias/bridge.c",
            *sorted(rt.glob("wasm-rt*-impl.c")),
            "-o",
            "rerank.dll",
        ],
        cwd=work,
        check=True,
    )
    shutil.copy2(work / "rerank.dll", out)


def src(stem):
    return (lm / "bin" / stem).read_text(encoding="utf8")


def part(s, a, b):
    return s[s.index(a) : s.index(b, s.index(a))]


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--wabt", type=Path)
parser.add_argument("--zig", type=Path)
parser.add_argument("--patched-source", type=Path, help="Offline patched lmfpd directory")
parser.add_argument("--check", action="store_true", help="Validate existing assets without rebuilding")
args = parser.parse_args()
if not args.check and not (args.wabt and args.zig):
    parser.error("Pass --wabt and --zig to build the assets")
if not args.check:
    temp = tempfile.TemporaryDirectory()
    work = Path(temp.name)
    lm = source(args.patched_source)
    out.mkdir(exist_ok=True)
    features = src("fpd-gbqws3kn.js")
    rank = src("fpd-r7exp63t.js")
    cli = src("fpd-hyeq2036.js")
    sample = src("fpd-5j832bm0.js")
    data = json.loads((lm / "data/unified_bank.json").read_text(encoding="utf8"))
    keys = ("id", "display_name", "family", "family_name", "response_count")
    bank = dict(
        built_at=data["built_at"],
        reference_sha256=data["reference_sha256"],
        models=[{k: row[k] for k in keys} for row in data["models"]],
    )
    (out / "models.json").write_text(
        json.dumps(bank, ensure_ascii=False, separators=(",", ":")), encoding="utf8"
    )
    shutil.copy2(lm / "data/shared_detector.bin", out)
    shutil.copy2(repo / "dubias/LICENSE.lmfpd", out)
    wasm = base64.b64decode(re.search(r'rerank_wasm_default = "([^"]+)"', rank)[1])
    compile_rank(wasm)
    # Inject only the runtime boundary. Keep the exact ordered operations, parser and model weights.
    features = part(features, "var VALUE_MIN", "function robustScoreCounts")
    core = (
        "const {parseNumbers,requestedNumbers,countNumbers,hellingerFeature,orderedBlockFeature}=(()=>{\n"
        + features
        + "\nreturn {parseNumbers,requestedNumbers,countNumbers,hellingerFeature,orderedBlockFeature}})();\n"
    )
    rank = part(rank, "function packGroup", "export {")
    rank = rank.replace("  const api = kernel();", "")
    rank = rank.replace(
        part(rank, "  const offset = api.allocate", "  input[0]"), "  const input=new Uint32Array(size);\n"
    )
    rank = rank.replace(
        part(rank, "  const output = version ===", "  const ranking = scores.slice()"),
        "  const delta=JSON.parse(nativeDelta(new Uint8Array(input.buffer).toBase64(),version));\n",
    )
    if "api." in rank:
        raise ValueError("Unconverted WASM call")
    rank = rank.replace(
        part(rank, "var referenceNorms", "function baseline"),
        "function nearest(x, id){ return nearestRef(id,new Uint8Array(new Float64Array(x).buffer).toBase64()) }\n",
    )
    challenge = part(cli, "function randomIndex", "// shared/detect-run.ts")
    challenge = challenge.replace(
        part(challenge, "function randomIndex", "function choose"),
        "function randomIndex(length){return randbelow(length)}\n",
    ).replace("crypto.randomUUID()", "uuid()")
    control = (
        part(sample, "var minimumNumbers", "var acceptedSample")
        + 'var acceptedSample = (sample) => sample.state === "complete" || sample.state === "truncated";\n'
    )
    control += part(cli, "function englishAnalysis", "async function runRound")

    manual = part(
        cli[cli.index("async function analyzeInput") :], "    const round = {", "    scoreRound(round"
    )
    core += (
        rank
        + challenge
        + control
        + """
let bank,detector;
function loadBank(meta,header,raw){
 bank=JSON.parse(meta);
 const floats=new Float32Array(Uint8Array.fromBase64(raw).buffer);
 detector=JSON.parse(header,(_,v)=>v && typeof v==='object' && '$f32' in v ? Array.from(floats.subarray(v.$f32,v.$f32+v.n)) : v);
 if (!supportsSharedDetector(bank,detector))throw Error('bank metadata mismatch');
}
function local(inputs){
 const entry=JSON.parse(inputs),outputs=entry,options={strict:false},state={rounds:[]};
 """
        + manual
        + """
 return finish(round);
}
function live(inputs){return finish(JSON.parse(inputs))}
function finish(round){
 scoreRound(round,{strict:false},bank,detector);
 return JSON.stringify({rounds:[round],scored_rounds:round.analysis?.results?.length?1:0,bank:{models:bank.models.length}});
}
function gen(arg){return JSON.stringify(generateChallenges(...JSON.parse(arg)))}
function numbers(text){return JSON.stringify(parseNumbers(text))}
"""
    )
    transport = src("detect-wa9brpmf.js")
    core += part(transport, "function record", "async function requestCodexCliSample")
    core += part(sample, "var cleanText =", "\n").replace(
        "stripVTControlCharacters(value)", r'String(value).replace(/\x1b\[[0-?]*[ -/]*[@-~]/g,"")'
    )
    core += "\nfunction parseCli(json){const [result,challenge,secs]=JSON.parse(json),signal={aborted:false},options={strict:false,timeoutMs:secs*1000};\n"
    core += part(transport, "  const sample = {", "  const report =")
    core += "try {\n" + part(transport, "    let finalText =", "  } catch (error) {\n    sample.state")
    core += '}catch(e){sample.state="failed";sample.error=String(e.message)} delete sample.transportSessionId;return JSON.stringify(sample)}\n'
    (out / "core.js").write_text(core, encoding="utf8")
    temp.cleanup()

# 构建机只加载核对过的产物，防止旧目录混入不匹配的引擎或权重。
artifacts = {
    "core.js": "bb77880f1b1d1ff8532ba7e9d79980ef048bd2f70e836ad798541c2b43db31e6",
    "models.json": "9ea4d1421bc23fa3c3e8cfcacf9450ab09924ca0c3af8c58f4235e53e16157a7",
    "rerank.dll": "75790efb329aa37caeb68a555fa835cf5efc447ac61e35f3ea704f2a227b9765",
    "shared_detector.bin": EXPECTED["data/shared_detector.bin"],
}
for name, digest in artifacts.items():
    if hashlib.sha256((out / name).read_bytes()).hexdigest() != digest:
        raise ValueError("Unexpected scoring asset: " + name)

sys.path.insert(0, str(repo / "hud"))
from score import Engine

engine = Engine(out)
engine.load()
# 固定的合成样本，同时覆盖模型排序和概率校准。
rng = random.Random(41)
samples = [
    {"text": " ".join(str(rng.randint(1, 160) + 185 * (i % 2)) for i in range(320)), "expected_count": 320}
    for j in range(3)
]
result = engine.run("local", samples)["rounds"][0]["analysis"]["results"]
if (
    len(result) != 89
    or result[0]["model"] != "gpt-4o"
    or abs(result[0]["probability"] - 0.5022455096921947) > 1e-12
):
    raise ValueError("Dubias self-test failed")
for p in sorted(out.iterdir()):
    print(p.name, hashlib.sha256(p.read_bytes()).hexdigest())
