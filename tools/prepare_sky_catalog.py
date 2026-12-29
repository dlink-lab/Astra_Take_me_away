"""Rebuild the offline J2000 atlas. See installer/THIRD-PARTY.md for sources."""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path


# HYG 合并了这些目视双星的分量。按 BSC5 的坐标核对后，使用同一恒星系统的 HR 编号。
SYSTEM_HR = {596: 595, 888: 887, 898: 897, 1190: 1189, 3206: 3207, 4058: 4057, 5506: 5505}


def checked(path, digest):
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f'Unexpected catalogue revision: {path.name}')
    return path


def build(folder):
    source = checked(folder/'hygdata_v41.csv',
                     'd9f69fd86bbf90a4e4d52b4c5c53eacfa6dfc0bfdef85bfd94f095e0bebe4ebd')
    figures = checked(folder/'lines.dat',
                      '8115433215be8cff8f5edec763d808ce21bad9704bcd5202be19b205d09cb4f1')
    stars, by_hr = [], {}
    with source.open(encoding='utf-8', newline='') as f:
        for row in csv.DictReader(f):
            if row['id'] == '0' or float(row['mag']) > 7.5:
                continue
            if row['hr']:
                by_hr[int(row['hr'])] = len(stars)
            # 赤经从小时转为度。色指数缺失时使用中性白色。
            stars.append([round(float(row['ra'])*15, 4), round(float(row['dec']), 4),
                          float(row['mag']), round(float(row['ci'] or .45), 2)])

    lines = {}
    for line in figures.read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        key, count, *ids = line.split()
        if len(ids) != int(count):
            raise ValueError(key)
        indices = [by_hr[SYSTEM_HR.get(hr, hr)] for hr in map(int, ids)]
        # 同一星座的回笔只画一次，否则亮度会叠加。
        edges = lines.setdefault(key, [])
        for a, b in zip(indices, indices[1:]):
            pair = sorted((a, b))
            if a != b and pair not in edges:
                edges.append(pair)
    if len(lines) != 88:
        raise ValueError('Incomplete constellation set')
    print(len(stars), 'stars,', len(lines), 'constellations,', sum(map(len, lines.values())), 'edges')
    payload = json.dumps(dict(stars=stars, lines=lines), separators=(',', ':')).encode()
    output = Path(__file__).resolve().parents[1]/'hud'/'sky_catalog.json.gz'
    with gzip.GzipFile(filename=str(output), mode='wb', mtime=0) as f:
        f.write(payload)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, help='Directory with hygdata_v41.csv and lines.dat')
    build(parser.parse_args().folder)
