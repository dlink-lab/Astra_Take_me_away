"""In-process JavaScript for an isolated child worker. No model or network access here."""

import ctypes as c, base64, secrets, uuid, json
from pathlib import Path
import quickjs


class Engine:
    def __init__(self, base):
        base = Path(base)
        self.q = q = quickjs.Context()
        q.set_max_stack_size(512 * 1024)
        self.lib = lib = c.CDLL(str(base / "rerank.dll"))
        lib.rank_delta.argtypes = (c.c_char_p, c.c_uint, c.c_int, c.POINTER(c.c_double))
        lib.rank_delta.restype = c.c_int

        def native(data, version):
            blob = base64.b64decode(data)
            out = (c.c_double * 4)()
            res = lib.rank_delta(blob, len(blob), int(version), out)
            if res:
                raise ValueError("rerank failed " + str(res))
            return json.dumps(list(out))

        q.add_callable("nativeDelta", native)
        lib.nearest_ref.argtypes = (c.c_char_p, c.c_int, c.c_int, c.c_char_p)
        lib.nearest_ref.restype = c.c_double
        self.refs = refs = []

        def nearest(i, query):
            n, d, vec = refs[int(i)]
            x = base64.b64decode(query)
            if len(x) != d * 8:
                raise ValueError("query dimensions")
            return lib.nearest_ref(vec, n, d, x)

        q.add_callable("nearestRef", nearest)
        q.add_callable("randbelow", secrets.randbelow)
        q.add_callable("uuid", lambda: str(uuid.uuid4()))
        q.eval((base / "core.js").read_text("utf8"))
        self.base = base

    def load(self):
        raw = (self.base / "shared_detector.bin").read_bytes()
        size = int.from_bytes(raw[:4], "little")
        start = (size + 7) // 4 * 4
        n = (len(raw) - start) // 4
        buf = bytearray(n * 4)
        for b in range(4):
            buf[b::4] = raw[start + b * n : start + (b + 1) * n]
        header = json.loads(raw[4 : 4 + size])
        refs = header["ranker"]["references"]
        for rows in refs:
            offset, dim = rows[0]["$f32"], rows[0]["n"]
            if not (
                7 <= len(rows) <= 10000
                and dim == 429
                and 0 <= offset <= n - dim * len(rows)
                and all(r["n"] == dim and r["$f32"] == offset + i * dim for i, r in enumerate(rows))
            ):
                raise ValueError("unexpected references")
            self.refs.append((len(rows), dim, bytes(buf[4 * offset : 4 * (offset + dim * len(rows))])))
        header["ranker"]["references"] = list(range(len(refs)))
        self.q.get("loadBank")(
            (self.base / "models.json").read_text("utf8"),
            json.dumps(header, separators=(",", ":")),
            base64.b64encode(buf).decode("ascii"),
        )

    def run(self, key, obj):
        return json.loads(self.q.get(key)(json.dumps(obj, ensure_ascii=False)))
