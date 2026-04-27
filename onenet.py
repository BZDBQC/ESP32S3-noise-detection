import network
import time
import ujson
from umqtt.simple import MQTTClient

# ==================== 配置区域 ====================
# WiFi 配置
WIFI_SSID = "俺不中嘞"
WIFI_PASSWORD = "88888888"

# OneNET 配置 (新版物模型)
PRODUCT_ID = "6uBWRQQ8Q6"
DEVICE_NAME = "esp-01s"
# token 保持不变，新版兼容
MQTT_PASSWORD = "version=2018-10-31&res=products%2F6uBWRQQ8Q6%2Fdevices%2Fesp-01s&et=2087989724&method=md5&sign=EmrZjz80EBuIx3Rovb8U%2FA%3D%3D"
MQTT_SERVER = "183.230.40.96"  # 或 mqtts.heclouds.com
MQTT_PORT = 1883

# ========== 新版物模型主题 ==========
# 1. 属性上报主题（发布）
PUB_TOPIC = f"$sys/{PRODUCT_ID}/{DEVICE_NAME}/thing/property/post"
# 2. 订阅平台回复主题（用于调试，查看上报结果）
REPLY_TOPIC = f"$sys/{PRODUCT_ID}/{DEVICE_NAME}/thing/property/post/reply"

# 属性名称（需与物模型定义一致）
DATASTREAM_ID = "noise"

# ==================== 全局变量 ====================
msg_id = 0
_client = None                          # MQTT客户端实例
_is_connected = False                   # 连接状态
_last_connect_attempt = 0               # 上次连接尝试时间
CONNECT_RETRY_INTERVAL_MS = 60000       # 重连间隔：1分钟
_connect_error_count = 0                # 连续连接错误计数

# ==================== 回调函数：处理平台回复 ====================
def mqtt_callback(topic, msg):
    """打印平台下发的消息，便于调试"""
    print("收到平台消息:")
    print("主题:", topic)
    print("内容:", msg)
    try:
        # 尝试解析为JSON，查看是否包含错误码
        data = ujson.loads(msg)
        if 'code' in data:
            if data['code'] == 200:
                print("✅ 数据上报成功！")
            else:
                print(f"❌ 数据上报失败，错误码: {data.get('code')}, 消息: {data.get('msg')}")
        elif 'err_code' in data:
            print(f"❌ 数据处理失败，错误码: {data.get('err_code')}, 消息: {data.get('err_msg')}")
    except:
        pass

# ==================== WiFi 连接 ====================
def wifi_connect(timeout=10):
    """
    连接WiFi
    :param timeout: 连接超时时间（秒）
    :return: True=成功, False=失败
    """
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    
    if wlan.isconnected():
        print('WiFi 已连接，IP:', wlan.ifconfig()[0])
        return True
    
    print('正在连接 WiFi...')
    wlan.connect(WIFI_SSID, WIFI_PASSWORD)
    
    while not wlan.isconnected() and timeout > 0:
        time.sleep(1)
        timeout -= 1
        
    if wlan.isconnected():
        print('WiFi 连接成功，IP:', wlan.ifconfig()[0])
        return True
    else:
        print('WiFi 连接失败')
        return False

def check_wifi_connection():
    """检查WiFi是否连接"""
    wlan = network.WLAN(network.STA_IF)
    return wlan.isconnected()

# ==================== MQTT 连接管理 ====================
def mqtt_connect():
    """
    建立MQTT连接
    :return: MQTT客户端实例或None
    """
    global msg_id, _client, _is_connected, _connect_error_count
    
    client_id = DEVICE_NAME
    user = PRODUCT_ID
    password = MQTT_PASSWORD

    client = MQTTClient(client_id, MQTT_SERVER, port=MQTT_PORT,
                        user=user, password=password, keepalive=60)
    # 设置回调函数
    client.set_callback(mqtt_callback)
    
    try:
        client.connect()
        print("MQTT 连接成功，设备已激活（在线）")
        
        # 订阅平台回复主题，以便知道数据上报结果
        client.subscribe(REPLY_TOPIC)
        print(f"已订阅回复主题: {REPLY_TOPIC}")
        
        _client = client
        _is_connected = True
        _connect_error_count = 0
        
        return client
    except Exception as e:
        print("MQTT 连接失败:", e)
        _connect_error_count += 1
        _is_connected = False
        return None

def check_mqtt_connection():
    """
    检查MQTT连接状态，如果断开则尝试重连
    采用非阻塞方式，不影响其他功能运行
    :return: True=连接正常, False=连接断开
    """
    global _client, _is_connected, _last_connect_attempt
    
    # 如果已连接，检查连接是否活跃
    if _is_connected and _client:
        try:
            # 发送PING或检查消息来验证连接
            _client.check_msg()
            return True
        except Exception as e:
            print(f"[OneNET] MQTT连接已断开: {e}")
            _is_connected = False
            _client = None
    
    # 检查是否需要尝试重连
    current_time = time.ticks_ms()
    if time.ticks_diff(current_time, _last_connect_attempt) < CONNECT_RETRY_INTERVAL_MS:
        return False  # 还未到重连时间
    
    # 尝试重连
    _last_connect_attempt = current_time
    
    # 先检查WiFi
    if not check_wifi_connection():
        print("[OneNET] WiFi未连接，尝试重连WiFi...")
        if not wifi_connect(timeout=5):
            print("[OneNET] WiFi重连失败，将在1分钟后重试")
            return False
    
    # 尝试MQTT连接
    print("[OneNET] 尝试重连MQTT...")
    client = mqtt_connect()
    if client:
        _is_connected = True
        _client = client
        print("[OneNET] MQTT重连成功")
        return True
    else:
        print(f"[OneNET] MQTT重连失败，将在1分钟后重试")
        return False

def get_connection_status():
    """获取连接状态"""
    return {
        "wifi_connected": check_wifi_connection(),
        "mqtt_connected": _is_connected,
        "error_count": _connect_error_count
    }

# ==================== 数据发布 ====================
def publish_noise_value(noise_value, timestamp=None):
    """
    发布单个噪声值到 OneNET（新版物模型格式）
    :param noise_value: 噪声值
    :param timestamp: 时间戳（毫秒），None表示当前时间
    :return: True=发送成功, False=发送失败
    """
    global msg_id, _client, _is_connected
    
    # 检查连接状态
    if not _is_connected or _client is None:
        print("[OneNET] MQTT未连接，无法上传")
        return False
    
    msg_id += 1
    
    # 构造属性数据
    property_data = {"value": float(noise_value)}
    if timestamp:
        property_data["time"] = timestamp
    
    payload = {
        "id": str(msg_id),
        "version": "1.0",
        "params": {
            DATASTREAM_ID: property_data
        }
    }
    
    payload_str = ujson.dumps(payload)
    
    try:
        _client.publish(PUB_TOPIC, payload_str)
        print(f"[OneNET] 已上传噪声: {noise_value} dB")
        
        # 检查平台回复
        _client.check_msg()
        return True
        
    except Exception as e:
        print(f"[OneNET] 上传失败: {e}")
        _is_connected = False
        _client = None
        return False

def publish_noise_values(values, timestamps=None):
    """
    发布多个噪声值到 OneNET（新版物模型格式）
    注意：OneNET物模型通常一次只上报一个值，这里循环上报多个
    :param values: 数值列表，如 [45.2, 48.7, 52.1]
    :param timestamps: 可选，与 values 等长的时间戳列表（毫秒级Unix时间戳）
    :return: 成功上传的数量
    """
    global msg_id, _client, _is_connected
    
    if not _is_connected or _client is None:
        print("[OneNET] MQTT未连接，无法上传")
        return 0
    
    if not values:
        return 0
    
    success_count = 0
    
    for i, value in enumerate(values):
        ts = timestamps[i] if timestamps and i < len(timestamps) else None
        if publish_noise_value(value, ts):
            success_count += 1
        time.sleep_ms(100)  # 间隔100ms避免发送过快
    
    return success_count

# ==================== 断网重传功能 ====================
def upload_pending_data(get_pending_func, mark_uploaded_func, max_count=10):
    """
    上传待发送的数据（断网重传）
    :param get_pending_func: 获取待上传数据的函数
    :param mark_uploaded_func: 标记数据已上传的函数
    :param max_count: 每次最多上传条数
    :return: 成功上传的数量
    """
    # 先检查连接
    if not check_mqtt_connection():
        print("[OneNET] 网络未连接，无法上传待发送数据")
        return 0
    
    # 获取待上传数据
    try:
        pending_data = get_pending_func(max_count)
    except Exception as e:
        print(f"[OneNET] 获取待上传数据失败: {e}")
        return 0
    
    if not pending_data:
        return 0
    
    print(f"[OneNET] 开始上传 {len(pending_data)} 条待发送数据...")
    
    success_records = []
    
    for record in pending_data:
        try:
            noise_value = record.get('noise')
            timestamp = record.get('timestamp')
            
            if noise_value is not None:
                if publish_noise_value(noise_value, timestamp):
                    success_records.append(record)
                time.sleep_ms(50)  # 短暂间隔
        except Exception as e:
            print(f"[OneNET] 上传单条数据失败: {e}")
    
    # 标记已上传的数据
    if success_records:
        try:
            mark_uploaded_func(success_records)
            print(f"[OneNET] 成功上传 {len(success_records)}/{len(pending_data)} 条数据")
        except Exception as e:
            print(f"[OneNET] 标记已上传数据失败: {e}")
    
    return len(success_records)

# ==================== 清理函数 ====================
def disconnect():
    """断开MQTT连接"""
    global _client, _is_connected
    if _client:
        try:
            _client.disconnect()
            print("[OneNET] MQTT已断开")
        except Exception as e:
            print(f"[OneNET] 断开连接时出错: {e}")
    _client = None
    _is_connected = False