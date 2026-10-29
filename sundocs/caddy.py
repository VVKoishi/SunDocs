from __future__ import annotations


def render_caddyfile(settings) -> str:
    sundocs = f"127.0.0.1:{settings.internal_port}"
    # 新版 mint dev 只监听 ::1，连 127.0.0.1 会被拒绝，页面就会 502。
    mint = f"[::1]:{settings.mint_port}"
    return (
        "{\n"
        "\tadmin off\n"
        "}\n"
        "\n"
        f"http://:{settings.site_port} {{\n"
        "\thandle /sun/sync* {\n"
        "\t\trespond 403\n"
        "\t}\n"
        "\thandle /mcp* {\n"
        f"\t\treverse_proxy {sundocs} {{\n"
        "\t\t\tflush_interval -1\n"
        "\t\t}\n"
        "\t}\n"
        "\thandle /sun/* {\n"
        f"\t\treverse_proxy {sundocs} {{\n"
        "\t\t\tflush_interval -1\n"
        "\t\t}\n"
        "\t}\n"
        "\t@markdown path_regexp ^/.+\\.md$\n"
        "\thandle @markdown {\n"
        "\t\trewrite * /sun/raw{path}\n"
        f"\t\treverse_proxy {sundocs}\n"
        "\t}\n"
        "\thandle /s/* {\n"
        f"\t\treverse_proxy {sundocs}\n"
        "\t}\n"
        "\thandle {\n"
        f"\t\treverse_proxy {mint}\n"
        "\t}\n"
        "}\n"
    )
