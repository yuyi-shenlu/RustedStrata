# 选址规则（20_expansion）
- 距矿点 <30px（extractor）；距其他建筑 >40px；距地图边界 >32px（协议硬边界）
- 优先距既有建筑或可达区域适中（60~300px）的矿点，避免 builder 长途穿越前线；地图 free_spots 只表示资源坐标存在，不保证地面路径可达。
- 落点附近（300px）无敌时才派 builder；有敌先走 60_defense
- 同一矿点不要重复指派给多个 builder；按本轮 tasks/ledger 检查现有承诺。代码不会代替 LLM 拦截重复目标。
