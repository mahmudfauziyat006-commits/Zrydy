pkill -f "openclaw gateway" 2>/dev/null
sleep 3
rm -f ~/.openclaw/.gateway.lock
openclaw gateway --port 18789 > ~/gateway.log 2>&1 &
sleep 30
grep -i "agent model" ~/gateway.log | tail -1
echo "--- DONE --- type Hi in Telegram now"
