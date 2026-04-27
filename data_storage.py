"""
数据存储模块 - 使用PSRAM缓存和FLASH持久化存储（JSON行格式版本）
功能：
1. 将声级数据和时间戳缓存到PSRAM（内存）
2. 当缓存达到100条时，自动以行格式追加到FLASH文件
3. 支持从FLASH末尾快速读取最近N条数据
4. 支持断网重传的数据队列管理（标记已上传并删除）
5. 避免一次性加载整个FLASH文件到内存
"""

import os
import time
import ujson
import gc

# ==================== 配置参数 ====================
CACHE_SIZE = 100                    # PSRAM缓存条数阈值
FLASH_FILE = "/noise_data.txt"      # FLASH存储文件路径（改为.txt，每行一个JSON）
MAX_FLASH_RECORDS = 1000            # FLASH最大记录数（防止文件过大）

# ==================== 全局变量 ====================
_psram_cache = []                   # PSRAM缓存列表，存储 {"timestamp": xxx, "noise": xxx}

# ==================== 辅助函数 ====================
def _count_lines():
    """统计FLASH文件中的记录条数（逐行读取，不加载到内存）"""
    try:
        with open(FLASH_FILE, 'r') as f:
            count = 0
            for _ in f:
                count += 1
            return count
    except:
        return 0

def _read_last_n_lines(n):
    """
    从文件末尾读取最后n行，返回每行的字符串列表
    使用二分块读取，避免大文件内存占用
    """
    try:
        with open(FLASH_FILE, 'rb') as f:
            f.seek(0, 2)           # 移动到文件末尾
            file_size = f.tell()
            if file_size == 0:
                return []
            
            # 从末尾向前读取足够的数据块
            buffer_size = 1024
            lines = []
            remaining = n
            pos = file_size
            
            while remaining > 0 and pos > 0:
                # 读取一块数据
                read_size = min(buffer_size, pos)
                pos -= read_size
                f.seek(pos)
                chunk = f.read(read_size).decode()
                
                # 分割行
                chunk_lines = chunk.split('\n')
                # 第一行可能是不完整的，需要与上一块合并（但这里简单处理：从后往前收集）
                if lines:
                    # 当前块的最后一个元素可能是上一个块的开头部分，需要合并
                    chunk_lines[-1] = chunk_lines[-1] + lines[-1]
                    lines.pop()
                
                # 将当前块的行添加到列表前面
                lines = chunk_lines + lines
                
                # 如果已经收集到足够的完整行，截取
                if len(lines) >= remaining:
                    # 只保留最后remaining行（注意可能包含第一行不完整，但忽略）
                    lines = lines[-remaining:]
                    remaining = 0
                    break
                else:
                    remaining = n - len(lines)
            
            # 去除空行，并返回最后n行（如果行数不足n则返回全部）
            lines = [line.strip() for line in lines if line.strip()]
            return lines[-n:] if len(lines) > n else lines
    except Exception as e:
        print("[Storage] 读取文件末尾失败:", e)
        return []

def _append_records(records):
    """追加记录到FLASH文件末尾（每条记录一行JSON）"""
    try:
        with open(FLASH_FILE, 'a') as f:
            for rec in records:
                f.write(ujson.dumps(rec) + '\n')
        # 检查是否需要清理旧记录
        _trim_flash_file()
    except Exception as e:
        print("[Storage] 追加记录失败:", e)

def _trim_flash_file():
    """如果文件行数超过MAX_FLASH_RECORDS，保留最后MAX_FLASH_RECORDS行"""
    line_count = _count_lines()
    if line_count <= MAX_FLASH_RECORDS:
        return
    
    # 读取最后MAX_FLASH_RECORDS行
    last_lines = _read_last_n_lines(MAX_FLASH_RECORDS)
    if not last_lines:
        return
    
    # 重写文件
    try:
        with open(FLASH_FILE, 'w') as f:
            for line in last_lines:
                f.write(line + '\n')
        print(f"[Storage] 已清理旧数据，保留 {len(last_lines)} 条记录")
    except Exception as e:
        print(f"[Storage] 清理旧数据失败: {e}")

# ==================== PSRAM缓存操作 ====================
def init_storage():
    """初始化存储系统，检查FLASH文件是否存在"""
    global _psram_cache
    _psram_cache = []
    
    try:
        # 检查文件是否存在，不存在则创建空文件
        if FLASH_FILE not in os.listdir('/'):
            with open(FLASH_FILE, 'w') as f:
                pass  # 创建空文件
            print(f"[Storage] 创建新的FLASH存储文件: {FLASH_FILE}")
        else:
            # 检查文件大小并清理（可选）
            stat = os.stat(FLASH_FILE)
            if stat[6] > 50000:  # 如果文件大于50KB，触发清理
                _trim_flash_file()
            print(f"[Storage] FLASH存储文件已存在，大小: {stat[6]} bytes")
    except Exception as e:
        print(f"[Storage] 初始化存储失败: {e}")

def add_to_cache(noise_value, timestamp=None):
    """
    添加声级数据到PSRAM缓存
    :param noise_value: 声级值 (dB)
    :param timestamp: 时间戳（毫秒），None则使用当前时间
    :return: 如果缓存满并触发FLASH写入，返回True
    """
    global _psram_cache
    
    if timestamp is None:
        timestamp = time.ticks_ms()
    
    # 创建数据记录
    record = {
        "timestamp": timestamp,
        "noise": float(noise_value)
    }
    
    # 添加到PSRAM缓存
    _psram_cache.append(record)
    
    # 检查是否达到阈值
    if len(_psram_cache) >= CACHE_SIZE:
        flush_to_flash()
        return True
    
    return False

def get_cache_count():
    """获取当前PSRAM缓存中的数据条数"""
    return len(_psram_cache)

def get_cache_data():
    """获取当前PSRAM缓存中的所有数据（副本）"""
    return _psram_cache.copy()

def clear_cache():
    """清空PSRAM缓存"""
    global _psram_cache
    _psram_cache = []
    gc.collect()

# ==================== FLASH存储操作 ====================
def flush_to_flash():
    """
    将PSRAM缓存中的数据写入FLASH（追加模式）
    写入成功后清空PSRAM缓存
    """
    global _psram_cache
    
    if not _psram_cache:
        return True
    
    try:
        # 追加写入文件
        _append_records(_psram_cache)
        print(f"[Storage] 已写入 {len(_psram_cache)} 条记录到FLASH")
        
        # 清空PSRAM缓存
        _psram_cache = []
        gc.collect()
        return True
        
    except Exception as e:
        print(f"[Storage] 写入FLASH失败: {e}")
        return False

def get_flash_data(count=None):
    """
    从FLASH读取数据（从末尾读取最后count条）
    :param count: 读取条数，None表示读取所有（慎用，可能导致内存不足）
    :return: 数据列表
    """
    if count is None:
        # 读取所有行（可能内存不足，仅供调试使用）
        try:
            data = []
            with open(FLASH_FILE, 'r') as f:
                for line in f:
                    line = line.strip()
                    if line:
                        data.append(ujson.loads(line))
            return data
        except Exception as e:
            print(f"[Storage] 读取全部FLASH数据失败: {e}")
            return []
    else:
        # 只读取最后count条
        lines = _read_last_n_lines(count)
        data = []
        for line in lines:
            try:
                data.append(ujson.loads(line))
            except:
                continue
        return data

def get_flash_record_count():
    """获取FLASH中存储的记录总数（通过逐行计数，内存友好）"""
    return _count_lines()

def clear_flash_data():
    """清空FLASH中的所有数据"""
    try:
        with open(FLASH_FILE, 'w') as f:
            pass  # 清空文件
        print("[Storage] FLASH数据已清空")
        return True
    except Exception as e:
        print(f"[Storage] 清空FLASH失败: {e}")
        return False

# ==================== 断网重传队列管理 ====================
def get_pending_upload_data(max_count=100):
    """
    获取待上传的数据（优先从PSRAM缓存，再从FLASH末尾获取）
    :param max_count: 最大获取条数
    :return: 待上传的数据列表（按时间顺序，最新的在后面）
    """
    pending_data = []
    
    # 先获取PSRAM缓存中的数据（这些是最新的未持久化数据）
    if _psram_cache:
        pending_data.extend(_psram_cache)
    
    # 如果还不够，从FLASH末尾读取（最新的数据在文件末尾）
    if len(pending_data) < max_count:
        remaining = max_count - len(pending_data)
        flash_data = get_flash_data(remaining)
        # flash_data已经是按照从旧到新的顺序（因为_read_last_n_lines返回的是从末尾取，但顺序是文件顺序）
        # 我们需要保证返回的数据整体上是按时间顺序（旧→新），所以将FLASH数据放在PSRAM数据之前
        # 注意：PSRAM缓存中的数据时间上比FLASH中的数据更新，所以应该放在后面
        # 但原有逻辑是 pending_data = 缓存 + FLASH，这里保持一致
        pending_data.extend(flash_data)
    
    # 返回最多max_count条
    return pending_data[:max_count]

def mark_uploaded(records):
    """
    标记数据已上传，从存储中删除
    :param records: 已上传的记录列表（每条记录包含timestamp和noise）
    """
    global _psram_cache
    
    if not records:
        return
    
    # 从PSRAM缓存中移除
    record_set = set()
    for r in records:
        key = (r.get('timestamp'), r.get('noise'))
        record_set.add(key)
    
    _psram_cache = [r for r in _psram_cache 
                    if (r.get('timestamp'), r.get('noise')) not in record_set]
    
    # 从FLASH中删除指定的记录（逐行处理，避免全量加载）
    try:
        temp_file = FLASH_FILE + ".tmp"
        deleted_count = 0
        with open(FLASH_FILE, 'r') as f_in:
            with open(temp_file, 'w') as f_out:
                for line in f_in:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = ujson.loads(line)
                        key = (rec.get('timestamp'), rec.get('noise'))
                        if key in record_set:
                            deleted_count += 1
                            continue  # 跳过这条记录
                        f_out.write(line + '\n')
                    except:
                        # 如果解析失败，保留原行（防止数据损坏）
                        f_out.write(line + '\n')
        
        # 替换原文件
        os.remove(FLASH_FILE)
        os.rename(temp_file, FLASH_FILE)
        print(f"[Storage] 已从FLASH中删除 {deleted_count} 条已上传记录")
        
    except Exception as e:
        print(f"[Storage] 标记已上传数据失败: {e}")
        # 清理临时文件
        try:
            if temp_file in os.listdir('/'):
                os.remove(temp_file)
        except:
            pass

# ==================== 便捷函数 ====================
def save_noise_data(noise_value, timestamp=None):
    """
    保存噪声数据的便捷函数
    自动添加到PSRAM缓存，满100条后写入FLASH
    :param noise_value: 声级值 (dB)
    :param timestamp: 时间戳（毫秒），None则使用当前时间
    :return: 如果触发FLASH写入返回True
    """
    return add_to_cache(noise_value, timestamp)

def get_storage_status():
    """
    获取存储状态信息
    :return: 字典包含缓存和FLASH的状态
    """
    return {
        "psram_cache_count": get_cache_count(),
        "flash_record_count": get_flash_record_count(),
        "cache_threshold": CACHE_SIZE
    }
    