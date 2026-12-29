"""Keep only individually reviewed, version/configuration-only bundled CVE checks.

Never execute upstream checks during download/review. Changed/new checks require
source review; preserve unaffected checks rather than accepting new code silently.
"""
import base64
import gzip
import hashlib
import re

REVIEWED = {
    "cve-2019-5736": "60ba0e96d1b25064405889370cc738525d9719ae1401dce2e3e4fa720146ea06",
    "cve-2021-3156": "a42bd7a61828961c07fdf2d0e5e53d35b52c0af411f6158ebd9f0bb39b855735",
    "cve-2021-3560": "97ede999ed571f4124523932a993081bb1f269357579f25937975582f4cd8845",
    "cve-2021-4034": "7845835d04fe7f97e8391517569dc446ce4d204d55370bd542f15f2e01eb869b",
    "cve-2022-0847": "f576d6e87b848df7d531f15677acedb7d6c64069bf16757d259f77871aa1aaba",
    "cve-2022-25636": "a5d4f4f07853e8f294dab86c037a55de1209adb4db1cc1dc511bf984f96e76cc",
    "cve-2023-22809": "b1f34bd9ba68fe177f69bae735ef11a0fc81f30639d3faa49dc00ef43d3800b7",
}


def reviewed_cves(data):
    script = data.decode("utf-8")
    matches = list(re.finditer(r'lse_cve_list="(.*?)" #CVElistMARKER', script, re.S))
    if len(matches) != 1:
        raise ValueError("LSE bundle format changed; review required")
    match = matches[0]
    kept, included, omitted = [], [], []
    for token in match.group(1).split():
        code = gzip.decompress(base64.b64decode(token, validate=True))
        if len(code) > 256 * 1024:
            raise ValueError("Oversized LSE check")
        ids = re.findall(rb'lse_cve_id="([a-z0-9-]+)"', code)
        if len(ids) != 1:
            raise ValueError("Unrecognized LSE check identifier")
        name = ids[0].decode()
        if name in included or name in omitted:
            raise ValueError("Duplicate LSE check")
        if REVIEWED.get(name) == hashlib.sha256(code).hexdigest():
            kept.append(token)
            included.append(name)
        else:
            omitted.append(name)
    if not kept:
        raise ValueError("No reviewed CVE checks in LSE release")
    result = data
    if omitted:
        body = '\n' + '\n'.join(kept) + '\n'
        script = script[:match.start(1)] + body + script[match.end(1):]
        # Visible at runtime as well as in provenance; no misleading full coverage.
        notice = '\nprintf "%s\\n" "OSCP: omitted unreviewed CVE checks: ' + ', '.join(omitted) + '" >&2\n'
        script = script.replace('\n', notice, 1)
        result = script.encode()
    return result, {"policy": "reviewed-version-configuration-only", "included": included,
                    "omitted_pending_review": omitted, "modified": bool(omitted)}
