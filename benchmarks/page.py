"""The local page of the browser tasks: page.py VARIANT STATE_FILE PORT_FILE. The page reports its own state."""
import http.server
import sys

variant, state, port_file = sys.argv[1:4]
F = "<label for={0}>{1}</label><input id={0}>"
EIGHT = ["Тема урока", "Раздел", "Дата", "Учитель", "Цель", "Задачи", "Оборудование", "Домашнее задание"]
BODY = {
    "form": F.format("a", "Имя") + F.format("b", "Город") + F.format("c", "Комментарий") + "<button id=save>Сохранить</button>",
    "mask": F.format("a", "Телефон") + "<button id=save>Сохранить</button>",
    "table": "<p>Ход урока</p><div class=e id=h contenteditable></div><button id=save>Сохранить</button>",
    "eight": "".join(F.format(f"f{i}", n) for i, n in enumerate(EIGHT)) + "<button id=save>Сохранить</button>",
    "select": "<label for=a>Класс</label><select id=a><option>не выбран<option>7<option>8<option>9<option>10</select>"
              "<button id=save>Сохранить</button>",
    "load": "<button id=go>Загрузить код</button><p id=out></p>" + F.format("a", "Код") + "<button id=save>Сохранить</button>",
    "value": "<p>Номер договора</p><p class=big>ДГ-48213-К</p>",
}[variant]
PAGE = """<!doctype html><meta charset=utf-8><title>Учебная страница</title><style>
body{font:17px sans-serif;margin:24px 60px}label,p{display:block;margin:10px 0 3px}input,select,.e{box-sizing:border-box;width:640px;font:inherit;padding:6px}
.e{border:1px solid #888;min-height:90px}td,th{border:1px solid #888;padding:3px 10px}button{font:inherit;padding:8px 18px;margin:14px 0;display:block}.big{font-size:30px}</style>
<h2>Учебная страница</h2>""" + BODY + """<span id=msg></span><script>
const $=i=>document.getElementById(i);let saved=0
if($('save'))$('save').onclick=()=>{saved++;$('msg').textContent='Сохранено'}
if($('go'))$('go').onclick=()=>{$('out').textContent='Загрузка...';setTimeout(()=>$('out').textContent='Код: 7391',6000)}
if('VARIANT'=='mask')$('a').oninput=e=>{const d=e.target.value.replace(/\\D/g,'').replace(/^[78]/,'').slice(0,10);
 e.target.value=d?'+7 ('+d.slice(0,3)+(d.length>3?') '+d.slice(3,6):'')+(d.length>6?'-'+d.slice(6,8):'')+(d.length>8?'-'+d.slice(8):''):''}
setInterval(()=>fetch('/s',{method:'POST',body:JSON.stringify({saved,values:[...document.querySelectorAll('input,select')].map(x=>x.value),
 rows:[...document.querySelectorAll('.e tr')].map(r=>[...r.cells].map(c=>c.innerText.trim()))})}),200)</script>""".replace("VARIANT", variant)


class Handler(http.server.BaseHTTPRequestHandler):
    def reply(self, body=b""):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(PAGE.encode())

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        with open(state, "wb") as f:
            f.write(data)
        self.reply()

    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
with open(port_file, "w") as f:
    f.write(str(server.server_port))
server.serve_forever()
