import os
import time
import subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import redis

USERS_DIR = Path("/mnt/users/users/")
MAX_WORKERS = 2
CHECK_INTERVAL = 10  # seconds
PROCESSED_USERS_FILE = Path("/root/processed_users.txt")

# 连接 Redis (请根据实际情况配置密码，这里假设本地免密或已配置好环境变量)
try:
    r = redis.Redis(host='localhost', port=6379, db=0, password='1234qwer')
except Exception as e:
    print(f"Redis 连接初始化失败: {e}")

def get_processed_users():
    if not PROCESSED_USERS_FILE.exists():
        return set()
    with open(PROCESSED_USERS_FILE, "r") as f:
        return set(line.strip() for line in f if line.strip())

def mark_user_processed(user_id):
    with open(PROCESSED_USERS_FILE, "a") as f:
        f.write(f"{user_id}\n")

def process_user(user_id):
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 开始处理用户: {user_id}", flush=True)
    try:
        # 假设使用的是 wgs_pipeline 虚拟环境
        cmd = f"source /root/miniconda3/bin/activate wgs_pipeline && python3 /root/wgs_pipeline.py -u {user_id}"
        process = subprocess.Popen(cmd, shell=True, executable='/bin/bash', stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        
        # 实时打印输出，或者重定向到日志文件
        log_file = f"/root/wgs_{user_id}_run.log"
        with open(log_file, "w") as f:
            for line in iter(process.stdout.readline, b''):
                f.write(line.decode('utf-8'))
        
        process.wait()
        if process.returncode == 0:
            print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 用户 {user_id} 基础处理完成，开始大模型解读", flush=True)
            
            # 基础处理完成后，调用 LLM 进行解读
            llm_cmd = f"source /root/miniconda3/bin/activate wgs_pipeline && python3 /root/llm_interpreter.py -u {user_id}"
            llm_process = subprocess.Popen(llm_cmd, shell=True, executable='/bin/bash', stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            
            llm_log_file = f"/root/llm_{user_id}_run.log"
            with open(llm_log_file, "w") as f:
                for line in iter(llm_process.stdout.readline, b''):
                    f.write(line.decode('utf-8'))
            
            llm_process.wait()
            
            if llm_process.returncode == 0:
                print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 用户 {user_id} 大模型解读完成", flush=True)
                mark_user_processed(user_id)
                
                # 报告生成完毕，将报告文件夹路径推送到 Redis 队列
                report_dir = f"/mnt/oss/reports/{user_id}/interpreted/"
                try:
                    r.lpush('task_queue', report_dir)
                    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 已将报告路径推送到 Redis: {report_dir}", flush=True)
                except Exception as redis_err:
                    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 推送 Redis 失败: {redis_err}", flush=True)
            else:
                print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 用户 {user_id} 大模型解读失败，返回码: {llm_process.returncode}", flush=True)
                
        else:
            print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 用户 {user_id} 处理失败，返回码: {process.returncode}", flush=True)
    except Exception as e:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 处理用户 {user_id} 时发生异常: {e}", flush=True)

def main():
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] WGS 队列管理器已启动，监听目录: {USERS_DIR}", flush=True)
    print(f"最大并发数: {MAX_WORKERS}", flush=True)
    
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {}
        
        while True:
            try:
                if not USERS_DIR.exists():
                    print(f"警告: 目录 {USERS_DIR} 不存在，等待中...", flush=True)
                    time.sleep(CHECK_INTERVAL)
                    continue

                processed_users = get_processed_users()
                
                # 获取当前目录下的所有文件夹名作为用户 ID
                current_users = set(
                    d.name for d in USERS_DIR.iterdir() if d.is_dir()
                )
                
                # 找出尚未处理且当前不在处理队列中的新用户
                new_users = current_users - processed_users - set(futures.keys())
                
                for user_id in new_users:
                    # 检查 FASTQ 文件是否已存在且在过去 60 秒内未被修改
                    user_dir = USERS_DIR / user_id
                    fq1 = user_dir / f"{user_id}_1.fq.gz"
                    fq2 = user_dir / f"{user_id}_2.fq.gz"
                    
                    if fq1.exists() and fq2.exists():
                        now = time.time()
                        mtime1 = os.path.getmtime(fq1)
                        mtime2 = os.path.getmtime(fq2)
                        if now - mtime1 > 60 and now - mtime2 > 60:
                            print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 发现新用户: {user_id}，文件已就绪，加入队列", flush=True)
                            future = executor.submit(process_user, user_id)
                            futures[user_id] = future
                        else:
                            print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 用户 {user_id} 文件仍在上传中，等待...", flush=True)
                    else:
                        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 发现新用户目录 {user_id}，但 FASTQ 文件尚未完全生成，等待...", flush=True)
                
                # 清理已完成的 future
                completed_users = []
                for user_id, future in futures.items():
                    if future.done():
                        completed_users.append(user_id)
                
                for user_id in completed_users:
                    del futures[user_id]
                    
            except Exception as e:
                print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 队列管理器发生异常: {e}", flush=True)
                
            time.sleep(CHECK_INTERVAL)

if __name__ == "__main__":
    main()
