# main.py - 主程序：整合噪声检测、OLED显示、按键控制、OneNET上传、存储和报警
import time
import ujson
from machine import Pin
from oled_driver import OLED
from microphone import SoundLevelMeter
import onenet
import data_storage
import noise_alert

# ==================== 全局变量 ====================
msg_id = 0                    # 消息ID计数器

# ==================== 配置参数 ====================
# 按键引脚
KEY_UP_PIN = 0
KEY_DOWN_PIN = 1
KEY_LEFT_PIN = 2
KEY_RIGHT_PIN = 3

# 噪声采集间隔（毫秒）
SAMPLE_INTERVAL_MS = 100
CURVE_BUFFER_LEN = 128

# 上传间隔初始值
UPLOAD_INTERVAL = 10
UPLOAD_INTERVAL_MIN = 1
UPLOAD_INTERVAL_MAX = 60

# 运行模式
MODE_NORMAL = 0      # 普通模式
MODE_LOW_POWER = 1   # 低功耗模式
current_mode = MODE_NORMAL

# 噪声缓冲区
noise_buffer = [0] * CURVE_BUFFER_LEN
buffer_index = 0
current_noise = 0.0
last_sample_time = 0
last_upload_time = 0
last_retry_upload_time = 0
upload_interval = UPLOAD_INTERVAL

# 按键标志
key_up_flag = False
key_down_flag = False
key_left_flag = False
key_right_flag = False

# ==================== 按键中断处理 ====================
def key_up_handler(pin):
    global key_up_flag
    key_up_flag = True

def key_down_handler(pin):
    global key_down_flag
    key_down_flag = True

def key_left_handler(pin):
    global key_left_flag
    key_left_flag = True

def key_right_handler(pin):
    global key_right_flag
    key_right_flag = True

def init_keys():
    key_up = Pin(KEY_UP_PIN, Pin.IN, Pin.PULL_UP)
    key_down = Pin(KEY_DOWN_PIN, Pin.IN, Pin.PULL_UP)
    key_left = Pin(KEY_LEFT_PIN, Pin.IN, Pin.PULL_UP)
    key_right = Pin(KEY_RIGHT_PIN, Pin.IN, Pin.PULL_UP)
    key_up.irq(trigger=Pin.IRQ_FALLING, handler=key_up_handler)
    key_down.irq(trigger=Pin.IRQ_FALLING, handler=key_down_handler)
    key_left.irq(trigger=Pin.IRQ_FALLING, handler=key_left_handler)
    key_right.irq(trigger=Pin.IRQ_FALLING, handler=key_right_handler)

# ==================== 显示相关函数 ====================
def draw_curve(oled, buffer):
    """绘制噪声曲线，buffer中元素为dB值（范围约20-130）"""
    oled.rect(0, 32, 128, 32, 0, fill=True)
    
    def map_dB_to_y(dB):
        y = int(63 - (63 - 32) * (dB - 20) / (130 - 20))
        if y < 32: y = 32
        if y > 63: y = 63
        return y
    
    for i in range(1, CURVE_BUFFER_LEN):
        if buffer[i-1] > 0 and buffer[i] > 0:
            x1 = i-1
            y1 = map_dB_to_y(buffer[i-1])
            x2 = i
            y2 = map_dB_to_y(buffer[i])
            oled.line(x1, y1, x2, y2, 1)

def update_display(oled, noise_value, upload_interval, mode):
    oled.clear()
    oled.text("Noise:", 0, 0, 1)
    oled.text("{:.1f} dB".format(noise_value), 70, 0, 1)
    
    # 显示运行模式
#     mode_text = "Normal" if mode == MODE_NORMAL else "Low Power"
#     oled.text("Mode:", 0, 10, 1)
#     oled.text(mode_text, 40, 10, 1)
    
    # 显示上传间隔
    upload_interval_current = upload_interval
    if mode == MODE_LOW_POWER:
        upload_interval_current = 60
    oled.text("Interval:", 0, 20, 1)
    oled.text("{} s".format(upload_interval_current), 70, 20, 1)
    
    # 显示状态
#     status_text = noise_alert.get_status_text(noise_alert.check_noise_level(noise_value)[0])
#     oled.text("Status:", 0, 30, 1)
#     oled.text(status_text, 50, 30, 1)
#     
#     # 显示存储状态
#     storage_status = data_storage.get_storage_status()
#     oled.text("Cache:{}/{}".format(storage_status["psram_cache_count"], storage_status["cache_threshold"]), 0, 40, 1)
#     oled.text("Flash:{}".format(storage_status["flash_record_count"]), 0, 50, 1)
    
    # 总是显示噪声曲线
    draw_curve(oled, noise_buffer)
    
    oled.show()

# ==================== 上传数据函数 ====================
def upload_noise(noise_value):
    global msg_id
    if not onenet._is_connected:
        print("[Main] MQTT客户端未连接，数据将缓存待重传")
        return False
    msg_id += 1
    payload = {
        "id": str(msg_id),
        "version": "1.0",
        "params": {
            onenet.DATASTREAM_ID: {"value": noise_value}
        }
    }
#     if timestamp:
#         payload["params"][onenet.DATASTREAM_ID]["time"] = timestamp
    payload_str = ujson.dumps(payload)
    try:
        onenet._client.publish(onenet.PUB_TOPIC, payload_str)
        print("[Main] 已上传噪声: {:.1f} dB".format(noise_value))
        onenet._client.check_msg()
        return True
    except Exception as e:
        print("[Main] 上传失败:", e)
        return False

# ==================== 主程序 ====================
def main():
    global last_sample_time, last_upload_time, last_retry_upload_time
    global current_noise, noise_buffer, buffer_index, current_mode
    global key_up_flag, key_down_flag, key_left_flag, key_right_flag
    global upload_interval

    # 1. 初始化OLED（添加容错处理）
    print("[Main] 初始化OLED...")
    oled = None
    try:
        oled = OLED(scl_pin=8, sda_pin=7, width=128, height=64)
        print("[Main] OLED初始化成功")
    except OSError as e:
        print("[Main] OLED初始化失败:", e)
        print("[Main] 程序将继续运行，但无显示功能")

    # 2. 初始化数据存储模块
    print("[Main] 初始化数据存储...")
    data_storage.init_storage()

    # 3. 初始化报警系统
    print("[Main] 初始化报警系统...")
    noise_alert.init_alert_system()

    # 4. 初始化麦克风
    print("[Main] 初始化麦克风...")
    spl_data = [
    38.1, 44.6, 47.0, 47.3, 50.3, 52.5, 53.5, 55.6, 57.3, 60.2,
    62.0, 63.3, 66.7, 69.5, 72.7, 74.7, 75.8, 77.0, 78.5, 78.9,
    79.9, 81.4, 83.2, 85.6, 87.3, 88.3, 90.2, 92.3, 93.7, 95.0,
    96.3, 97.4]
    dbfs_data = [
    -53.6, -54.6, -54.4, -53.7, -51.8, -50.7, -49.8, -48.3, -47.2, -44.7,
    -44.3, -37.7, -34.2, -31.8, -29.9, -28.3, -26.9, -25.8, -24.7, -23.7,
    -22.9, -21.4, -19.9, -17.4, -15.6, -16.2, -13.9, -12.0, -10.2, -9.2,
    -7.8, -6.4]
    meter = SoundLevelMeter(
        sck_pin=5, ws_pin=6, sd_pin=4,
        use_a_weighting=True,
        ma_length=3,
        debug=False
    )
    meter.calibrate_from_points(spl_data, dbfs_data)

    # 预热5秒
    print("[Main] 预热麦克风5秒...")
    start = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), start) < 5000:
        meter.get_processed_samples()
        time.sleep_ms(50)
    meter.reset_smoother()
    print("[Main] 预热完成")

    # 5. 连接WiFi
    print("[Main] 连接WiFi...")
    if not onenet.wifi_connect():
        print("[Main] WiFi连接失败，继续运行（将自动重试）...")

    # 6. 连接MQTT
    print("[Main] 连接MQTT...")
    try:
        client = onenet.mqtt_connect()
        if client is None:
            print("[Main] MQTT连接失败，继续运行（将自动重试）...")
    except Exception as e:
        print("[Main] MQTT连接异常:", e)

    # 7. 初始化按键中断
    init_keys()

    # 8. 初始化时间戳
    last_sample_time = time.ticks_ms()
    last_upload_time = time.ticks_ms()
    last_retry_upload_time = time.ticks_ms()

    # 主循环
    print("[Main] 进入主循环...")
    try:
        while True:
            now_ms = time.ticks_ms()

            # 采集噪声（根据模式调整频率）
            sample_interval = SAMPLE_INTERVAL_MS
            if current_mode == MODE_LOW_POWER:
                sample_interval = SAMPLE_INTERVAL_MS * 100  # 低功耗模式：1%的频率
                
            if time.ticks_diff(now_ms, last_sample_time) >= sample_interval:
                current_noise = meter.get_dbspl()
                noise_buffer[buffer_index] = current_noise
                buffer_index = (buffer_index + 1) % CURVE_BUFFER_LEN
                last_sample_time = now_ms

                # 保存到PSRAM/FLASH
                data_storage.save_noise_data(current_noise, now_ms)

                # 检查噪声阈值并报警
                status, need_upload = noise_alert.check_noise_level(current_noise)

                # 如果超过高阈值，立即上传
                if need_upload:
                    print("[Main] 噪声超过阈值{} dB，立即上传!".format(noise_alert.THRESHOLD_HIGH))
                    upload_noise(current_noise)

            # 处理按键标志
            if key_up_flag:
                key_up_flag = False
                upload_interval += 5
                if upload_interval > UPLOAD_INTERVAL_MAX:
                    upload_interval = UPLOAD_INTERVAL_MAX
                print("[Main] 上传间隔增加至:", upload_interval, "秒")
            if key_down_flag:
                key_down_flag = False
                upload_interval -= 5
                if upload_interval < UPLOAD_INTERVAL_MIN:
                    upload_interval = UPLOAD_INTERVAL_MIN
                print("[Main] 上传间隔减少至:", upload_interval, "秒")
            if key_left_flag:
                key_left_flag = False
                upload_noise(current_noise)
            if key_right_flag:
                key_right_flag = False
                current_mode = MODE_LOW_POWER if current_mode == MODE_NORMAL else MODE_NORMAL
                if current_mode == MODE_LOW_POWER:
                    print("[Main] 切换到低功耗模式")
                    print("[Main] - 噪声检测频率: 1%")
                    print("[Main] - 上传间隔: 1分钟")
                    print("[Main] - OLED显示: 关闭")
                else:
                    print("[Main] 切换到普通模式")
                    print("[Main] - 噪声检测频率: 正常")
                    print("[Main] - 上传间隔: {}秒".format(upload_interval))
                    print("[Main] - OLED显示: 开启")
                    if oled is not None:
                        try:
                            oled.power(True)
                        except Exception as e:
                            print("[Main] 开启OLED失败:", e)

            # 定时上传（根据模式调整间隔）
            upload_interval_current = upload_interval
            if current_mode == MODE_LOW_POWER:
                upload_interval_current = 60  # 低功耗模式：1分钟上传一次
                
            if time.ticks_diff(now_ms, last_upload_time) >= upload_interval_current * 1000:
                if onenet._is_connected:
                    upload_noise(current_noise)
                last_upload_time = now_ms

            # 断网重传：定期尝试上传待发送的数据
            if time.ticks_diff(now_ms, last_retry_upload_time) >= 60000:  # 每分钟检查一次
                uploaded = 0
                if onenet.check_mqtt_connection():
                    # 连接成功，尝试上传待发送数据
                    try:
                        uploaded = onenet.upload_pending_data(
                            data_storage.get_pending_upload_data,
                            data_storage.mark_uploaded,
                            max_count=10
                        )
                        if uploaded > 0:
                            print("[Main] 本次重传成功上传 {} 条数据".format(uploaded))
                    except Exception as e:
                        print("[Main] 断网重传失败:", e)
                last_retry_upload_time = now_ms

            # 刷新显示（仅在OLED初始化成功且非低功耗模式时）
            if oled is not None:
                try:
                    if current_mode == MODE_LOW_POWER:
                        # 低功耗模式：关闭OLED
                        oled.power(False)
                    else:
                        # 普通模式：更新显示
                        update_display(oled, current_noise, upload_interval, current_mode)
                except Exception as e:
                    print("[Main] 显示更新失败:", e)

            # 保持MQTT连接活跃（非阻塞检查）
            onenet.check_mqtt_connection()

            time.sleep_ms(10)

    except KeyboardInterrupt:
        print("[Main] 程序终止")
    finally:
        onenet.disconnect()
        noise_alert.deinit()
        meter.deinit()
        print("[Main] 资源已释放")

if __name__ == "__main__":
    main()
