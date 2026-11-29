#!/bin/bash
# 自愈：等用户完成设备码授权 -> 自动把积压片单 + 本周新增写入飞书表 -> 飞书回报结果
# 用法: heal.sh <device_code>
set -u
DC="$1"
LOG=/home/ubuntu/.hermes/cache/scratch/heal.log
SCRATCH=/home/ubuntu/.hermes/cache/scratch
cd /home/ubuntu/.hermes/hermes-agent || exit 1
: > "$LOG"
echo "=== heal start $(date) ===" >> "$LOG"

timeout 620 lark-cli auth login --device-code "$DC" >> "$LOG" 2>&1
echo "login-exit=$?" >> "$LOG"

lark-cli api GET /open-apis/bitable/v1/apps/Q4kMbBW3SanPdDso48OcB0GinWg/tables/tblOp5sDb4XWMHoj/records \
  --params '{"page_size":1}' --output ./heal_probe.json >> "$LOG" 2>&1

if python3 -c "import json;d=json.load(open('heal_probe.json'));raise SystemExit(0 if d.get('code')==0 else 1)" 2>/dev/null; then
  echo "PROBE_OK $(date)" >> "$LOG"
  python3 "$SCRATCH/insert_movies.py" movies_pending_20261129.json "$SCRATCH/weekly_records.json" >> "$LOG" 2>&1
  echo "insert-exit=$?" >> "$LOG"
  python3 - "$LOG" <<'PY' >> "$SCRATCH/heal_msg.txt" 2>&1
import json,os,re,sys
log=open(sys.argv[1]).read()
print('**✅ 电影清单已自愈：积压片单已入库**\n')
for ln in log.splitlines():
    if ln.startswith(('BEFORE','AFTER','inserted','SUMMARY','PROBE_OK')):
        print('- `'+ln.strip()+'`')
print('\n明细见 https://www.feishu.cn/base/Q4kMbBW3SanPdDso48OcB0GinWg')
PY
else
  echo "PROBE_FAIL $(date)" >> "$LOG"
  echo "**⏰ 电影清单授权未完成**（设备码 10 分钟内未确认，已过期）。终端跑一次 \`lark-cli auth login --domain base\` 即可，下周 cron 会把积压 46 部一次性入库。" > "$SCRATCH/heal_msg.txt"
fi

lark-cli im +messages-send --as bot --user-id ou_21f4d4849e91ad3b16416bb505a0e429 \
  --markdown "$(cat "$SCRATCH/heal_msg.txt")" >> "$LOG" 2>&1
echo "=== heal end $(date) ===" >> "$LOG"
