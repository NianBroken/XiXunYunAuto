# 这个模块维护签到提交时需要的地址解析和坐标文本格式化工具。
# 参考 HAR 中 signin_rsa 请求：province、city、origin_latitude、origin_longitude 都需要单独提交。
from __future__ import annotations

import re

# 直辖市列表：这些城市在没有「省」前缀时，省市同名。
DIRECT_CITY_PREFIXES = {"北京", "上海", "天津", "重庆"}


def extract_province_city(address: str) -> tuple[str, str]:
    # 从完整地址中提取省份和城市，返回值允许为空字符串。
    # 参考实现来自真实客户端抓包与多个开源项目的综合行为：
    #   广东省深圳市南山区...      -> (广东省, 深圳市)
    #   内蒙古自治区呼和浩特市...  -> (内蒙古自治区, 呼和浩特市)
    #   香港特别行政区...          -> (香港特别行政区, )
    #   北京市朝阳区...            -> (北京市, 北京市)
    text = str(address or "").strip()
    if not text:
        return "", ""

    province = ""
    city = ""

    # 第一优先级：省 / 自治区 / 特别行政区前缀。
    province_match = re.search(r"^(.{2,20}?(?:省|自治区|特别行政区))", text)
    if province_match:
        province = province_match.group(1)
        rest = text[len(province):]
    else:
        # 没有省级前缀时，尝试把开头的「xx市」当作直辖市处理。
        first_city_match = re.search(r"^(.{2,10}?市)", text)
        if first_city_match:
            province = first_city_match.group(1)
            rest = text[len(province):]
        else:
            return "", ""

    # 第二优先级：省级前缀之后出现的第一个「xx市」作为城市。
    city_match = re.search(r"^(.{1,20}?市)", rest)
    if city_match:
        city = city_match.group(1)
    elif province.endswith("市"):
        # 直辖市场景下省市同名。
        city = province
    elif province in {"香港特别行政区", "澳门特别行政区"}:
        city = province
    return province, city


def format_coordinate_plaintext(value: object) -> str:
    # 参考 HAR：origin_latitude/origin_longitude 使用 6 位小数的明文坐标文本。
    # 当坐标不是数字时原样返回去空白结果，保持请求不至于因此中断。
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return f"{float(text):.6f}"
    except ValueError:
        return text
