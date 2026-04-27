"""
INMP441 麦克风模块驱动 (带多点校准，滑动平均窗口=3)
- 根据用户提供的多点数据自动计算平均校准偏移
- 输出平滑后的 dB SPL
- 支持 A 计权
- 滑动平均窗口=3，影响范围仅3个读数
"""

from machine import I2S, Pin
import math
import time

# A计权滤波器系数 (16kHz)
_AWEIGHT_GAIN = 1.00197834654696
_AWEIGHT_B1 = -1.986920458344451
_AWEIGHT_B2 = 0.986963226946616
_AWEIGHT_A1 = 1.995178510504166
_AWEIGHT_A2 = -0.995184322194091

class SoundLevelMeter:
    def __init__(self, sck_pin=5, ws_pin=6, sd_pin=4,
                 sample_rate=16000, bits=32, format=I2S.MONO,
                 ibuf_size=20000, samples_per_read=512,
                 use_a_weighting=True,
                 ma_length=3,          # 滑动平均窗口长度
                 calib_offset=0.0,      # 可直接设置偏移
                 debug=False):
        """
        ma_length: 滑动平均窗口长度（决定影响范围）
        calib_offset: 校准偏移，使得 dbspl = dbfs + calib_offset
        """
        self.sample_rate = sample_rate
        self.bits = bits
        self.format = format
        self.samples_per_read = samples_per_read
        self.bytes_per_sample = bits // 8
        self.use_a_weighting = use_a_weighting
        self.ma_length = ma_length
        self.calib_offset = calib_offset
        self.debug = debug

        self.byte_buf = bytearray(samples_per_read * self.bytes_per_sample)

        # I2S 初始化
        self.i2s = I2S(
            0,
            sck=Pin(sck_pin),
            ws=Pin(ws_pin),
            sd=Pin(sd_pin),
            mode=I2S.RX,
            bits=bits,
            format=format,
            rate=sample_rate,
            ibuf=ibuf_size
        )

        # A计权滤波器状态
        self.v1 = 0.0
        self.v2 = 0.0

        # 滑动平均缓冲区
        self.rms_buffer = []          # 用于平滑 RMS

        print("SoundLevelMeter 初始化完成")
        print(f"  A计权: {'开启' if use_a_weighting else '关闭'}")
        print(f"  滑动平均窗口长度: {ma_length}")
        if calib_offset != 0:
            print(f"  校准偏移: {calib_offset:.2f} dB")

    def deinit(self):
        self.i2s.deinit()
        print("I2S 已释放")

    # ---------- 解析函数 ----------
    def _parse_32bit_to_24bit(self, data_bytes):
        samples = []
        for i in range(0, len(data_bytes), 4):
            val_32bit = (data_bytes[i] |
                         (data_bytes[i+1] << 8) |
                         (data_bytes[i+2] << 16) |
                         (data_bytes[i+3] << 24))
            val_24bit_unsigned = val_32bit >> 8   # 左对齐，右移8位
            # 符号扩展
            if val_24bit_unsigned & 0x800000:
                val_signed = val_24bit_unsigned | (~0xffffff)
            else:
                val_signed = val_24bit_unsigned
            samples.append(val_signed)
        return samples

    def _parse_16bit(self, data_bytes):
        samples = []
        for i in range(0, len(data_bytes), 2):
            val = data_bytes[i] | (data_bytes[i+1] << 8)
            if val & 0x8000:
                val |= ~0xffff
            samples.append(val)
        return samples

    def read_raw_samples(self):
        num_read = self.i2s.readinto(self.byte_buf)
        if num_read == 0:
            return []
        valid_bytes = num_read - (num_read % self.bytes_per_sample)
        if valid_bytes == 0:
            return []
        data = self.byte_buf[:valid_bytes]
        if self.bits == 32:
            return self._parse_32bit_to_24bit(data)
        else:
            return self._parse_16bit(data)

    # ---------- A计权滤波器 ----------
    def apply_a_weighting(self, sample):
        v = sample + _AWEIGHT_A1 * self.v1 + _AWEIGHT_A2 * self.v2
        y = _AWEIGHT_GAIN * (v + _AWEIGHT_B1 * self.v1 + _AWEIGHT_B2 * self.v2)
        self.v2 = self.v1
        self.v1 = v
        return y

    # ---------- 获取处理后的样本（去直流 + A计权） ----------
    def get_processed_samples(self, samples=None):
        if samples is None:
            samples = self.read_raw_samples()
            if not samples:
                return []

        if self.debug:
            mean_raw = sum(samples) / len(samples)
            max_raw = max(samples)
            min_raw = min(samples)
            print(f"原始样本 均值={mean_raw:.2f} 最大={max_raw} 最小={min_raw}")

        # 帧平均去直流
        mean_val = sum(samples) / len(samples)
        dc_removed = [s - mean_val for s in samples]

        # A计权
        if self.use_a_weighting:
            processed = [self.apply_a_weighting(s) for s in dc_removed]
        else:
            processed = dc_removed

        return processed

    # ---------- RMS 计算 ----------
    def compute_rms(self, samples):
        if not samples:
            return 0.0
        sum_sq = sum(s * s for s in samples)
        return math.sqrt(sum_sq / len(samples))

    def get_instant_rms(self, samples=None):
        """瞬时 RMS（无平滑）"""
        proc = self.get_processed_samples(samples)
        if not proc:
            return 0.0
        return self.compute_rms(proc)

    def get_smoothed_rms(self, samples=None):
        """
        滑动平均平滑 RMS
        窗口长度由 ma_length 决定
        """
        proc = self.get_processed_samples(samples)
        if not proc:
            if self.rms_buffer:
                return self.rms_buffer[-1]
            else:
                return 0.0

        rms = self.compute_rms(proc)
        self.rms_buffer.append(rms)
        if len(self.rms_buffer) > self.ma_length:
            self.rms_buffer.pop(0)

        return sum(self.rms_buffer) / len(self.rms_buffer)

    # ---------- dBFS 转换 ----------
    def rms_to_dbfs(self, rms, peak=8388607):
        if rms <= 0:
            return float('-inf')
        return 20 * math.log10(rms / peak)

    def get_instant_dbfs(self, samples=None):
        """瞬时 dBFS（无平滑）"""
        rms = self.get_instant_rms(samples)
        return self.rms_to_dbfs(rms)

    def get_dbfs(self, samples=None):
        """平滑后的 dBFS（基于滑动平均 RMS）"""
        rms = self.get_smoothed_rms(samples)
        return self.rms_to_dbfs(rms)

    # ---------- 校准 ----------
    def set_calibration_offset(self, offset):
        """直接设置校准偏移（dB）"""
        self.calib_offset = offset
        print(f"校准偏移量设置为: {self.calib_offset:.2f} dB")

    def calibrate_from_points(self, spl_list, dbfs_list):
        """
        根据多点数据计算平均校准偏移
        spl_list: 实际声压级列表 (dB SPL)
        dbfs_list: 对应的测量 dBFS 值列表
        """
        if len(spl_list) != len(dbfs_list) or len(spl_list) == 0:
            print("错误：数据点列表长度不一致或为空")
            return
        offsets = [spl - dbfs for spl, dbfs in zip(spl_list, dbfs_list)]
        avg_offset = sum(offsets) / len(offsets)
        self.calib_offset = avg_offset
        print(f"根据 {len(spl_list)} 个数据点计算的平均校准偏移: {avg_offset:.2f} dB")
        print("各点偏移: " + ", ".join([f"{o:.1f}" for o in offsets]))

    def get_dbspl(self, samples=None):
        """平滑后的 dB SPL（已校准）"""
        dbfs = self.get_dbfs(samples)
        return dbfs + self.calib_offset

    # ---------- 重置平滑器 ----------
    def reset_smoother(self):
        self.rms_buffer = []
        print("平滑器已重置")


# ==================== 使用示例 ====================
if __name__ == "__main__":
    # 配置参数
    MA_WINDOW = 3               # 滑动平均窗口长度（影响范围=窗口长度）
    OUTPUT_INTERVAL_MS = 200    # 输出间隔（毫秒）
    PREHEAT_SECONDS = 5         # 预热时间（秒），让滤波器稳定

    # 你提供的校准数据
    spl_data = [34.5, 64, 66.5, 68.5, 75.5, 76.8, 78.5, 80, 82]
    dbfs_data = [-75, -49.5, -46.3, -44.6, -42.5, -41, -38.5, -35.3, -34.5]

    # 创建声级计对象
    meter = SoundLevelMeter(
        sck_pin=5,
        ws_pin=6,
        sd_pin=4,
        use_a_weighting=True,
        ma_length=MA_WINDOW,
        debug=False
    )

    # 使用你的数据进行校准
    meter.calibrate_from_points(spl_data, dbfs_data)

    print(f"\n=== 开始预热 {PREHEAT_SECONDS} 秒，请保持环境安静... ===")
    start = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), start) < PREHEAT_SECONDS * 1000:
        # 预热期间读取数据，让滤波器稳定
        meter.get_processed_samples()
        time.sleep_ms(50)

    # 预热结束后重置平滑器，使初始值适应当前环境
    meter.reset_smoother()
    print("预热完成，开始测量\n")
    print(f"滑动平均窗口长度: {MA_WINDOW}，影响范围 ≈ {MA_WINDOW} 个读数")
    print("输出: 平滑后的 dB SPL (已校准)")

    try:
        while True:
            dbspl = meter.get_dbspl()
            print("dB SPL: {:.1f}".format(dbspl))
            time.sleep_ms(OUTPUT_INTERVAL_MS)
    except KeyboardInterrupt:
        print("\n停止")
    finally:
        meter.deinit()
        