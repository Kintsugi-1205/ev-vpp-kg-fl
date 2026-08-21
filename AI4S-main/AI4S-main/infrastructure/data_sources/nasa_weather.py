"""NASA POWER API weather data fetcher for Shanghai LCA calculations."""
from __future__ import annotations

import hashlib
import io
import calendar
from datetime import datetime, timedelta

import certifi
import pandas as pd
import requests

_NASA_URL = (
    "https://power.larc.nasa.gov/api/temporal/hourly/point?"
    "parameters=T2M,WS10M,ALLSKY_SFC_SW_DWN&"
    "community=RE&longitude=121.47&latitude=31.23&"
    "start={start}&end={end}&format=CSV"
)


def fetch_nasa_weather(year: int, month: int) -> pd.DataFrame | None:
    """Fetch hourly NASA POWER weather data for Shanghai for the given month.

    Returns a DataFrame with columns: T2M, WS10M, ALLSKY_SFC_SW_DWN, Local_MO,
    Local_DY, Local_HR (all in Beijing time), or None on failure.

    TLS 校验强制开启（``verify=certifi.where()``）；原始响应 SHA-256 写入
    ``df.attrs['source_sha256']`` / ``['source_url']`` 供 InputManifest 溯源。
    企业内网需代理根证书时设 ``REQUESTS_CA_BUNDLE`` 而非回退 ``verify=False``。
    """
    start_date = datetime(year, month, 1) - timedelta(days=1)
    _, last_day = calendar.monthrange(year, month)
    end_date = datetime(year, month, last_day) + timedelta(days=1)

    print(f"\n[1/7] 正在同步 NASA 卫星数据 (上海站点) 以获取 {year}-{month} 气象指纹...")
    url = _NASA_URL.format(
        start=start_date.strftime('%Y%m%d'),
        end=end_date.strftime('%Y%m%d'),
    )
    try:
        response = requests.get(url, timeout=20, verify=certifi.where())
        if response.status_code == 200:
            lines = response.text.split('\n')
            header_end = next(i + 1 for i, line in enumerate(lines) if "-END HEADER-" in line)
            df = pd.read_csv(io.StringIO("\n".join(lines[header_end:])))
            if df.empty:
                print(f"  [错误] NASA API 返回空数据，请检查日期 {year}-{month} 是否有效")
                return None
            df['DT_UTC'] = pd.to_datetime(df[['YEAR', 'MO', 'DY', 'HR']].rename(
                columns={'YEAR': 'year', 'MO': 'month', 'DY': 'day', 'HR': 'hour'}))
            df['DT_BJT'] = df['DT_UTC'] + pd.Timedelta(hours=8)
            df['Local_MO'] = df['DT_BJT'].dt.month
            df['Local_DY'] = df['DT_BJT'].dt.day
            df['Local_HR'] = df['DT_BJT'].dt.hour
            filtered = df[df['Local_MO'] == month].reset_index(drop=True)
            # 数据源哈希双校验：供 InputManifest 记账，链上可独立验证原始响应未被篡改
            filtered.attrs["source_sha256"] = hashlib.sha256(response.content).hexdigest()
            filtered.attrs["source_url"] = url
            return filtered
        else:
            print(f"  [错误] NASA API 返回 HTTP {response.status_code}，请稍后重试或检查网络连接")
            return None
    except requests.exceptions.Timeout:
        print(f"  [错误] NASA API 请求超时 (>20s)，请检查网络连接后重试")
        return None
    except requests.exceptions.ConnectionError:
        print(f"  [错误] 无法连接 NASA API 服务器，请检查网络连接")
        return None
    except Exception as e:
        print(f"  [错误] 气象数据获取失败: {type(e).__name__}: {e}")
        return None
