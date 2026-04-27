from machine import Pin, SoftI2C
import ssd1306
import time

class OLED:
    """OLED 显示屏控制类，封装常用显示功能"""
    
    def __init__(self, scl_pin=8, sda_pin=7, width=128, height=64, i2c_addr=None):
        self.width = width
        self.height = height
        self.i2c = SoftI2C(scl=Pin(scl_pin), sda=Pin(sda_pin), freq=100000)
        
        if i2c_addr is None:
            i2c_addr = self._scan_i2c_addr()
            if i2c_addr is None:
                raise OSError("未找到OLED设备，请检查硬件连接")
        
        self.addr = i2c_addr
        print(f"[OLED] 使用I2C地址: 0x{self.addr:02X}")
        
        try:
            self.oled = ssd1306.SSD1306_I2C(width, height, self.i2c, addr=i2c_addr)
            self.clear()
            self.show()
        except OSError as e:
            print(f"[OLED] 初始化失败: {e}")
            raise
    
    def _scan_i2c_addr(self):
        print("[OLED] 扫描I2C设备...")
        devices = self.i2c.scan()
        if devices:
            print(f"[OLED] 发现I2C设备: {[hex(d) for d in devices]}")
            for addr in [0x3C, 0x3D]:
                if addr in devices:
                    return addr
            return devices[0]
        else:
            print("[OLED] 未发现I2C设备")
            return None
    
    def clear(self):
        self.oled.fill(0)
    
    def show(self):
        self.oled.show()
    
    def text(self, text, x, y, color=1):
        self.oled.text(text, x, y, color)
    
    def line(self, x1, y1, x2, y2, color=1):
        self.oled.line(x1, y1, x2, y2, color)
    
    def rect(self, x, y, w, h, color=1, fill=False):
        if fill:
            self.oled.fill_rect(x, y, w, h, color)
        else:
            self.oled.rect(x, y, w, h, color)
    
    def circle(self, x, y, r, color=1, fill=False):
        if fill:
            self.oled.fill_circle(x, y, r, color)
        else:
            self.oled.circle(x, y, r, color)
    
    def pixel(self, x, y, color=1):
        self.oled.pixel(x, y, color)
    
    def scroll(self, dx, dy):
        self.oled.scroll(dx, dy)
    
    def invert(self, invert):
        self.oled.invert(invert)
    
    # ========== 新增电源控制方法 ==========
    def poweron(self):
        """开启显示（唤醒）"""
        # 发送 SSD1306 开启显示命令
        self.oled.write_cmd(0xAF)
        # 如果底层驱动有 poweron 方法则调用（兼容）
        if hasattr(self.oled, 'poweron'):
            self.oled.poweron()
    
    def poweroff(self):
        """关闭显示（休眠）"""
        # 发送 SSD1306 关闭显示命令
        self.oled.write_cmd(0xAE)
        if hasattr(self.oled, 'poweroff'):
            self.oled.poweroff()
    
    def power(self, on):
        """开关屏幕（兼容旧接口）"""
        if on:
            self.poweron()
        else:
            self.poweroff()
            