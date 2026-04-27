"""
噪声阈值检测与报警模块
功能：
1. 根据声级阈值控制LED指示灯和蜂鸣器
   - < 75 dB: 绿灯长亮
   - 75-85 dB: 蜂鸣器低频短时警告，黄灯亮
   - > 85 dB: 蜂鸣器高频短时警报，红灯亮，立即上传数据
"""

from machine import Pin, PWM
import time

# ==================== 配置参数 ====================
# 阈值设置
THRESHOLD_LOW = 75          # 低阈值 (dB)
THRESHOLD_HIGH = 85         # 高阈值 (dB)

# 引脚配置（根据实际硬件修改）
LED_GREEN_PIN = 10          # 绿灯引脚
LED_YELLOW_PIN = 11         # 黄灯引脚
LED_RED_PIN = 12            # 红灯引脚
BUZZER_PIN = 13             # 蜂鸣器引脚

# 蜂鸣器频率设置
BUZZER_FREQ_LOW = 1000      # 低频警告 (Hz)
BUZZER_FREQ_HIGH = 3000     # 高频警报 (Hz)
BUZZER_DURATION_MS = 200    # 蜂鸣器持续时间 (ms)

# ==================== 全局变量 ====================
_led_green = None
_led_yellow = None
_led_red = None
_buzzer = None

_last_alert_time = 0        # 上次报警时间
_alert_cooldown_ms = 500    # 报警冷却时间 (防止过于频繁)

# ==================== 初始化函数 ====================
def init_alert_system(green_pin=LED_GREEN_PIN, yellow_pin=LED_YELLOW_PIN, 
                      red_pin=LED_RED_PIN, buzzer_pin=BUZZER_PIN):
    """
    初始化报警系统（LED和蜂鸣器）
    :param green_pin: 绿灯引脚
    :param yellow_pin: 黄灯引脚
    :param red_pin: 红灯引脚
    :param buzzer_pin: 蜂鸣器引脚
    """
    global _led_green, _led_yellow, _led_red, _buzzer
    
    # 初始化LED引脚
    _led_green = Pin(green_pin, Pin.OUT)
    _led_yellow = Pin(yellow_pin, Pin.OUT)
    _led_red = Pin(red_pin, Pin.OUT)
    
    # 初始化蜂鸣器PWM
    _buzzer = PWM(Pin(buzzer_pin))
    _buzzer.duty(0)  # 初始静音
    
    # 初始状态：绿灯亮
    _set_led_state(green=True, yellow=False, red=False)
    
    print(f"[Alert] 报警系统初始化完成")
    print(f"[Alert] 低阈值: {THRESHOLD_LOW} dB, 高阈值: {THRESHOLD_HIGH} dB")

# ==================== LED控制 ====================
def _set_led_state(green=False, yellow=False, red=False):
    """设置LED状态"""
    if _led_green:
        _led_green.value(1 if green else 0)
    if _led_yellow:
        _led_yellow.value(1 if yellow else 0)
    if _led_red:
        _led_red.value(1 if red else 0)

def set_green_led(state=True):
    """设置绿灯状态"""
    if _led_green:
        _led_green.value(1 if state else 0)

def set_yellow_led(state=True):
    """设置黄灯状态"""
    if _led_yellow:
        _led_yellow.value(1 if state else 0)

def set_red_led(state=True):
    """设置红灯状态"""
    if _led_red:
        _led_red.value(1 if state else 0)

def turn_off_all_leds():
    """关闭所有LED"""
    _set_led_state(green=False, yellow=False, red=False)

# ==================== 蜂鸣器控制 ====================
def _beep(frequency, duration_ms):
    """
    发出蜂鸣声
    :param frequency: 频率 (Hz)
    :param duration_ms: 持续时间 (ms)
    """
    if _buzzer is None:
        return
    
    try:
        _buzzer.freq(frequency)
        _buzzer.duty(512)  # 50% 占空比
        time.sleep_ms(duration_ms)
        _buzzer.duty(0)    # 静音
    except Exception as e:
        print(f"[Alert] 蜂鸣器错误: {e}")

def beep_low():
    """发出低频警告声"""
    _beep(BUZZER_FREQ_LOW, BUZZER_DURATION_MS)

def beep_high():
    """发出高频警报声"""
    _beep(BUZZER_FREQ_HIGH, BUZZER_DURATION_MS)

def stop_buzzer():
    """停止蜂鸣器"""
    if _buzzer:
        _buzzer.duty(0)

# ==================== 阈值检测主函数 ====================
def check_noise_level(noise_db):
    """
    检测噪声级别并执行相应动作
    :param noise_db: 当前声级 (dB)
    :return: 返回状态码和是否需要立即上传
             (status, need_upload)
             status: 0=正常(绿), 1=警告(黄), 2=危险(红)
             need_upload: True=需要立即上传数据
    """
    global _last_alert_time
    
    current_time = time.ticks_ms()
    need_upload = False
    status = 0
    
    if noise_db < THRESHOLD_LOW:
        # 正常范围：绿灯长亮
        _set_led_state(green=True, yellow=False, red=False)
        status = 0
        
    elif THRESHOLD_LOW <= noise_db <= THRESHOLD_HIGH:
        # 警告范围：低频警告 + 黄灯
        _set_led_state(green=False, yellow=True, red=False)
        status = 1
        
        # 检查冷却时间
        if time.ticks_diff(current_time, _last_alert_time) > _alert_cooldown_ms:
            beep_low()
            _last_alert_time = current_time
            
    else:  # noise_db > THRESHOLD_HIGH
        # 危险范围：高频警报 + 红灯 + 立即上传
        _set_led_state(green=False, yellow=False, red=True)
        status = 2
        need_upload = True
        
        # 检查冷却时间
        if time.ticks_diff(current_time, _last_alert_time) > _alert_cooldown_ms:
            beep_high()
            _last_alert_time = current_time
    
    return status, need_upload

# ==================== 获取状态函数 ====================
def get_thresholds():
    """获取当前阈值设置"""
    return {
        "threshold_low": THRESHOLD_LOW,
        "threshold_high": THRESHOLD_HIGH
    }

def get_status_text(status_code):
    """获取状态文本描述"""
    status_map = {
        0: "正常",
        1: "警告",
        2: "危险"
    }
    return status_map.get(status_code, "未知")

# ==================== 清理函数 ====================
def deinit():
    """释放资源"""
    stop_buzzer()
    turn_off_all_leds()
    if _buzzer:
        _buzzer.deinit()
    print("[Alert] 报警系统已释放")


# ==================== 测试代码 ====================
if __name__ == "__main__":
    print("测试噪声报警模块...")
    
    # 初始化
    init_alert_system()
    
    # 模拟测试
    test_values = [70, 76, 88, 72, 80, 90]
    
    for noise in test_values:
        print(f"\n测试声级: {noise} dB")
        status, need_upload = check_noise_level(noise)
        print(f"状态: {get_status_text(status)}, 需要上传: {need_upload}")
        time.sleep(2)
    
    # 清理
    deinit()
    print("测试完成")
