"""Lab10 N96151150 | Windows 模擬版。安裝 requirements.txt 後執行。
輸入 before / after 比較無天氣工具時的指令，normal 還原完整工具。
"""
import os
import httpx
import time
import json
import urllib.parse
import urllib.request
from getpass import getpass

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

# ============================================================
# 設定：填入實際接線的腳位（BOARD 編號，同 Lab3）
# 腳位為 None 時為模擬模式，只印出動作
# ============================================================
LED_PIN = None      # 例如 11
BUZZER_PIN = None   # 例如 12
MODEL = "gemini-3.5-flash-lite"

SYSTEM_INSTRUCTION = """你是控制樹莓派的助理，用繁體中文簡短回答。
需要資料或要控制硬體時就呼叫工具，不要自己編造數值。
條件不成立時就不要執行動作，並說明原因。"""

# ============================================================
# GPIO 初始化（無 RPi.GPIO 或腳位為 None 時為模擬模式）
# ============================================================
try:
    import RPi.GPIO as GPIO
except ImportError:
    GPIO = None

SIMULATE = GPIO is None or LED_PIN is None or BUZZER_PIN is None
if not SIMULATE:
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BOARD)
    GPIO.setup(LED_PIN, GPIO.OUT)
    GPIO.setup(BUZZER_PIN, GPIO.OUT)
    buzzer_pwm = GPIO.PWM(BUZZER_PIN, 523)  # 523 Hz，大約是 C5（同 Lab3）


def log(text):
    """印出工具呼叫紀錄"""
    print(f"  🔧 {text}")


# ============================================================
# 工具：每個工具都是一般的 Python 函式
# Gemini 依函式名稱、參數型別、docstring 判斷何時使用
# ============================================================
def set_led(on: bool) -> dict:
    """打開或關閉 LED 燈。on=True 開燈，on=False 關燈。"""
    log(f"set_led(on={on})")
    if not SIMULATE:
        GPIO.output(LED_PIN, GPIO.HIGH if on else GPIO.LOW)
    return {"led": "on" if on else "off"}


def beep(times: int) -> dict:
    """讓蜂鳴器嗶嗶叫。times 是要響幾聲（1～10）。"""
    times = max(1, min(int(times), 10))
    log(f"beep(times={times})")
    for _ in range(times):
        if not SIMULATE:
            buzzer_pwm.start(50)
        time.sleep(0.2)
        if not SIMULATE:
            buzzer_pwm.stop()
        time.sleep(0.2)
    return {"beeped": times}


MORSE = {"A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....",
         "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.",
         "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
         "Y": "-.--", "Z": "--..", "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
         "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----."}


def morse(text: str) -> dict:
    """用 LED 和蜂鳴器同時打出摩斯密碼。text 只能是英文字母和數字，例如 SOS。"""
    text = "".join(c for c in text.upper() if c in MORSE or c == " ")
    code = " ".join(MORSE.get(c, "/") for c in text)
    log(f"morse(text={text!r})  →  {code}")
    for c in text:
        for symbol in MORSE.get(c, ""):
            if not SIMULATE:
                GPIO.output(LED_PIN, GPIO.HIGH)
                buzzer_pwm.start(50)
            time.sleep(0.2 if symbol == "." else 0.6)  # 短音 0.2 秒、長音 0.6 秒
            if not SIMULATE:
                GPIO.output(LED_PIN, GPIO.LOW)
                buzzer_pwm.stop()
            time.sleep(0.2)
        time.sleep(0.4)  # 字母間隔
    return {"sent": text, "code": code}


def get_pi_status() -> dict:
    """讀取樹莓派目前的 CPU 溫度（攝氏）和 CPU 負載。"""
    if os.name == "nt" or not os.path.isfile("/sys/class/thermal/thermal_zone0/temp"):
        log("get_pi_status() → 模擬 CPU 45°C，負載 0.35")
        return {"cpu_temp_c": 45.0, "load_1min": 0.35, "simulated": True}
    with open("/sys/class/thermal/thermal_zone0/temp") as f:
        temp = round(int(f.read()) / 1000, 1)
    load = round(os.getloadavg()[0], 2)
    log(f"get_pi_status()  →  CPU {temp}°C, 負載 {load}")
    return {"cpu_temp_c": temp, "load_1min": load}


def get_weather(city: str) -> dict:
    """查詢台灣某個城市現在的氣溫（攝氏）和濕度。city 請用英文，例如 Tainan、Taipei、Kaohsiung。"""
    def get_json(url):
        with urllib.request.urlopen(url, timeout=10) as r:
            return json.loads(r.read())

    geo = get_json("https://geocoding-api.open-meteo.com/v1/search?"
                   + urllib.parse.urlencode({"name": city, "count": 1, "language": "zh", "countryCode": "TW"}))
    if not geo.get("results"):
        log(f"get_weather(city={city!r})  →  找不到")
        return {"error": f"找不到台灣的 {city}"}
    place = geo["results"][0]
    now = get_json("https://api.open-meteo.com/v1/forecast?"
                   + urllib.parse.urlencode({"latitude": place["latitude"], "longitude": place["longitude"],
                                             "current": "temperature_2m,relative_humidity_2m"}))["current"]
    log(f"get_weather(city={city!r})  →  {place['name']} {now['temperature_2m']}°C, 濕度 {now['relative_humidity_2m']}%")
    return {"city": place["name"], "temp_c": now["temperature_2m"], "humidity": now["relative_humidity_2m"]}


def alert_signal(times: int) -> dict:
    """發出同步聲光警示，LED 閃爍並讓蜂鳴器同步響起。times 為次數（1～10）。"""
    times = max(1, min(int(times), 10))
    log(f"alert_signal(times={times})")
    for i in range(times):
        if SIMULATE:
            print(f"  [模擬] LED 與蜂鳴器同步警示 {i+1}/{times}")
        else:
            GPIO.output(LED_PIN, GPIO.HIGH)
            buzzer_pwm.start(50)
            time.sleep(0.3)
            buzzer_pwm.stop()
            GPIO.output(LED_PIN, GPIO.LOW)
            time.sleep(0.3)
    return {"alert_times": times, "simulated": SIMULATE}


# Lab10-2：新增的工具加入這個清單
#          控制 GPIO 的程式放在 if not SIMULATE: 裡面（模擬模式時跳過）
TOOLS = [set_led, beep, morse, get_pi_status, get_weather, alert_signal]

BASE_INSTRUCTION = SYSTEM_INSTRUCTION
SYSTEM_INSTRUCTION += """
只能呼叫目前清單中提供的工具。查詢城市氣溫須有天氣查詢工具，不可用 CPU 溫度代替。
若缺少適合工具或查詢失敗，說明無法取得資料，不可猜測或執行後續條件動作。"""


def settings(mode):
    tools = TOOLS if mode == "normal" else [t for t in TOOLS if t is not get_weather]
    if mode == "before":
        return tools, BASE_INSTRUCTION
    instruction = SYSTEM_INSTRUCTION
    if mode == "after":
        instruction += "目前沒有天氣查詢工具。若動作取決於無法取得的資料，請說明無法判斷並停止，不要執行該動作。"
    return tools, instruction


# ============================================================
# 主程式：與 Gemini 對話，輸入 exit 結束
# ============================================================
def main():
    global buzzer_pwm
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY") or getpass("請輸入 Gemini API Key：").strip()
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(
        timeout=25000, retry_options=types.HttpRetryOptions(attempts=1)))
    print("Gemini 單次網路等待上限設定為 25 秒，停用自動重試。")

    mode = "normal"
    print("Lab10 N96151150 |", "模擬模式" if SIMULATE else "實體模式")
    print("normal 完整工具 | before 修改前 | after 修改後 | exit 離開")
    print("每個問題使用獨立對話。")
    try:
        while True:
            text = input("你：").strip()
            if text.lower() in ("exit", "quit"):
                break
            if not text:
                continue
            if text.lower() in ("before", "after", "normal"):
                mode = text.lower()
                print("已切換模式：", mode)
                continue
            tools, instruction = settings(mode)
            print(f"[{mode}] 工具：" + ", ".join(t.__name__ for t in tools))
            try:
                chat = client.chats.create(
                    model=MODEL,
                    config=types.GenerateContentConfig(tools=tools, system_instruction=instruction),
                )
                reply = chat.send_message(text)
                print(f"AI：{reply.text}\n")
            except (httpx.TimeoutException, TimeoutError):
                print("網路等待逾時。請確認上方已執行的動作，再輸入下一題。")
            except KeyboardInterrupt:
                print("已中斷本題。")
            except errors.APIError as e:
                if e.code == 429:
                    print("429 請求太頻繁（免費額度每分鐘有上限），等一分鐘再試\n")
                else:
                    print(f"Gemini 回傳錯誤 {e.code}\n")
            except KeyError as e:
                key = str(e.args[0]) if e.args else ""
                if key in {t.__name__ for t in TOOLS}:
                    print(f"本題未完成，工具查找失敗：{key}。")
                else:
                    print("本題未完成，KeyError，缺少欄位或工具。")
            except Exception as e:
                print(f"本題未完成，錯誤類型：{type(e).__name__}")
    except (KeyboardInterrupt, EOFError):
        print()
    finally:
        if not SIMULATE:
            buzzer_pwm.stop()
            buzzer_pwm = None  # 先釋放 PWM 再 cleanup，避免結束時出現 PWM.__del__ 錯誤
            GPIO.cleanup()


if __name__ == "__main__":
    main()
