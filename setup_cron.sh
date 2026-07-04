#!/bin/bash
# 安装定时采集 cron job
# - 半小时采集 流量+推广：每整点和半点
# - 每日商品采集：每天 23:30

PYTHON=$(which python3)
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
LOG="$SCRIPT_DIR/cron_collect.log"

COLLECT_ALL="$SCRIPT_DIR/collect_all.py"
COLLECT_PRODUCTS="$SCRIPT_DIR/collect_products.py"

CRON_ALL="0,30 * * * * $PYTHON $COLLECT_ALL >> $LOG 2>&1"
CRON_PRODUCTS="30 23 * * * $PYTHON $COLLECT_PRODUCTS >> $LOG 2>&1"

CURRENT="$(crontab -l 2>/dev/null)"

added=0

if echo "$CURRENT" | grep -qE "collect_traffic\.py|collect_all\.py"; then
    echo "⚠️  collect_all.py cron 已存在，跳过"
else
    CURRENT="${CURRENT}
${CRON_ALL}"
    added=1
    echo "+ 新增: $CRON_ALL"
fi

if echo "$CURRENT" | grep -q "collect_products\.py"; then
    echo "⚠️  collect_products.py cron 已存在，跳过"
else
    CURRENT="${CURRENT}
${CRON_PRODUCTS}"
    added=1
    echo "+ 新增: $CRON_PRODUCTS"
fi

if [ $added -eq 1 ]; then
    echo "$CURRENT" | sed '/^$/d' | crontab -
    echo "✅ cron 已更新"
else
    echo "ℹ️  无变化"
fi

echo ""
echo "📋 当前任务:"
crontab -l | grep -E "collect_(all|products)\.py"
echo ""
echo "📋 查看日志: tail -f $LOG"
echo "📋 流量记录: cat $SCRIPT_DIR/traffic_log.jsonl"
echo "📋 推广记录: cat $SCRIPT_DIR/promo_log.jsonl"
echo "📋 商品记录: cat $SCRIPT_DIR/products_log.jsonl"
echo "📋 删除任务: crontab -e"
