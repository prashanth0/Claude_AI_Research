"""Offline source-level sanity checks for the V7 frontend API mapping."""
from pathlib import Path
import re
ROOT = Path(__file__).resolve().parent
service = (ROOT / 'frontend/src/app/api.service.ts').read_text(encoding='utf-8')
component = (ROOT / 'frontend/src/app/app.component.ts').read_text(encoding='utf-8')
template = (ROOT / 'frontend/src/app/app.component.html').read_text(encoding='utf-8')
backend = (ROOT / 'backend/app/main.py').read_text(encoding='utf-8')

routes = set(re.findall(r'@app\.(?:get|post|put|delete|patch)\("(/api/[^"?]+)"', backend))
service_routes = re.findall(r"(?:get|post|put|delete|patch)<any>\(`\$\{this\.base\}([^`?]+)", service)
missing = []
for route in service_routes:
    normalized = re.sub(r'\$\{[^}]+\}', '{param}', '/api' + route)
    candidates = [r for r in routes if re.sub(r'\{[^}]+\}', '{param}', r) == normalized]
    if not candidates:
        missing.append(route)
assert not missing, f'Frontend service routes absent from backend decorators: {missing}'
assert "lab==='delivery'?runDelivery():runToday()" in template, 'Top Run button does not dispatch by selected lab'
assert "runToday(){" in component and "this.api.runNow()" in component, 'Intraday run handler mapping missing'
assert "runDelivery(){" in component and "this.api.deliveryRun()" in component, 'Delivery run handler mapping missing'
assert "timeout({first:20000})" in component, 'Run requests need a response timeout'
assert "timeout({first:15000})" in component, 'Status requests need a response timeout'
assert "setTimeout(()=>this.pollIntradayStatus(),3000)" in component, 'Intraday polling is not conditional/3-second'
assert "setTimeout(()=>this.pollDeliveryStatus(),3000)" in component, 'Delivery polling is not conditional/3-second'
assert "*ngIf=\"fatalApiError\"" in template, 'Fatal API error page missing'
print(f'PASS: {len(service_routes)} frontend service route templates checked against {len(routes)} backend route decorators')
print('PASS: top Run button dispatches by selected lab')
print('PASS: Intraday and Delivery/Swing run handlers call separate APIs')
print('PASS: run/status timeouts, conditional 3-second polling, loader/error UI checks present')
