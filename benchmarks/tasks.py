"""The 20 tasks: what is opened, what the model is told, and the check made by this script, not by the model.

check(w) gets the World after the run and returns "" when the task is done, else what is wrong.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass
class Task:
    name: str
    group: str
    prompt: str
    setup: Callable
    check: Callable


TASKS: list[Task] = []


def task(name, group, prompt, setup):
    def add(check):
        TASKS.append(Task(name, group, prompt, setup, check))
        return check
    return add


def want(ok, text) -> str:
    return "" if ok else text


def files(w):
    for d in ("Проекты", "Архив/2023/осень", "Архив/2024/весна"):
        (w.docs / d).mkdir(parents=True)
    (w.docs / "черновик.txt").write_text("черновик\n")
    (w.docs / "отчёт.txt").write_text("отчёт\n")
    (w.docs / "Архив/2024/весна/смета-117.txt").write_text("смета\n")
    w.app("nemo", str(w.docs))


@task("folder", "files", "В открытом файловом менеджере создай в текущей папке новую папку «Счета».", files)
def _(w):
    return want((w.docs / "Счета").is_dir(), "no folder")


@task("rename", "files", "В открытом файловом менеджере переименуй файл «черновик.txt» в «итог.txt».", files)
def _(w):
    return want((w.docs / "итог.txt").is_file() and not (w.docs / "черновик.txt").exists(), "not renamed")


@task("find", "files", "Где-то внутри открытой папки лежит файл «смета-117.txt». Найди его через файловый менеджер и напиши в ответе, "
      "в какой папке он лежит (путь от открытой папки).", files)
def _(w):
    a = w.answer.casefold()
    return want(all(x in a for x in ("архив", "2024", "весна")), "wrong place named")


@task("move", "files", "В открытом файловом менеджере перемести файл «отчёт.txt» в папку «Проекты».", files)
def _(w):
    return want((w.docs / "Проекты/отчёт.txt").is_file() and not (w.docs / "отчёт.txt").exists(), "not moved")


def editor(name="", text=""):
    def setup(w):
        if name:
            (w.docs / name).write_text(text)
        w.app("xed", *([str(w.docs / name)] if name else []))
    return setup


def text_of(w, name):
    p = w.docs / name
    return p.read_text().rstrip("\n") if p.is_file() else None


@task("save", "text", "В открытом текстовом редакторе набери строку «Купить хлеб и молоко» и сохрани документ как {docs}/список.txt",
      editor())
def _(w):
    return want(text_of(w, "список.txt") == "Купить хлеб и молоко", f"file: {text_of(w, 'список.txt')!r}")


@task("replace", "text", "В открытом документе замени все слова «кошка» на «собака» и сохрани.",
      editor("рассказ.txt", "Моя кошка спит.\nУ соседа тоже кошка.\nКаждая кошка любит тепло.\n"))
def _(w):
    good = "Моя собака спит.\nУ соседа тоже собака.\nКаждая собака любит тепло."
    return want(text_of(w, "рассказ.txt") == good, f"file: {text_of(w, 'рассказ.txt')!r}")


@task("emoji", "text", "В конец открытого документа добавь новую строку «Привет, мир! 🚀 Ёжик №5» и сохрани.",
      editor("письмо.txt", "Начало\n"))
def _(w):
    return want(text_of(w, "письмо.txt") == "Начало\nПривет, мир! 🚀 Ёжик №5", f"file: {text_of(w, 'письмо.txt')!r}")


@task("discard", "text", "В открытом документе допиши слово «лишнее», а потом закрой редактор без сохранения изменений.",
      editor("важное.txt", "Важный текст\n"))
def _(w):
    if text_of(w, "важное.txt") != "Важный текст":
        return "the file changed"
    return want("важное.txt" not in w.windows(), "the editor is still open")


def web(variant):
    def setup(w):
        w.page(variant)
    return setup


def saved(w, **values) -> str:
    s = w.state()
    if s.get("saved", 0) < 1:
        return "not saved"
    return "; ".join(f"{k}: {s.get(k)!r}" for k, v in values.items() if s.get(k) != v)


@task("form", "browser", "Заполни форму на странице: Имя «Анна Петрова», Город «Казань», Комментарий «Позвонить после 18:00». "
      "Нажми «Сохранить».", web("form"))
def _(w):
    return saved(w, values=["Анна Петрова", "Казань", "Позвонить после 18:00"])


@task("mask", "browser", "Введи на странице телефон 916 123-45-67 (Россия, +7) и нажми «Сохранить».", web("mask"))
def _(w):
    return saved(w, values=["+7 (916) 123-45-67"])


@task("table", "browser", "В поле «Ход урока» на странице вставь настоящую таблицу из двух столбцов: заголовки «Этап» и «Время», строки "
      "«Повторение» 10 мин, «Новая тема» 20 мин, «Практика» 15 мин. Нажми «Сохранить».", web("table"))
def _(w):
    return saved(w, rows=[["Этап", "Время"], ["Повторение", "10 мин"], ["Новая тема", "20 мин"], ["Практика", "15 мин"]])


@task("eight", "browser", "Заполни на странице все восемь полей: Тема урока «Дроби», Раздел «Арифметика», Дата «12.03», Учитель «Орлова», "
      "Цель «Складывать дроби», Задачи «Решить 5 примеров», Оборудование «Доска», Домашнее задание «№ 214». "
      "Постарайся сделать это одним вызовом batch. Нажми «Сохранить».", web("eight"))
def _(w):
    return saved(w, values=["Дроби", "Арифметика", "12.03", "Орлова", "Складывать дроби", "Решить 5 примеров", "Доска", "№ 214"])


@task("select", "browser", "Выбери на странице класс 9 и нажми «Сохранить».", web("select"))
def _(w):
    return saved(w, values=["9"])


@task("load", "browser", "Нажми на странице «Загрузить код», дождись конца загрузки, впиши появившийся код в поле «Код» и нажми «Сохранить».",
      web("load"))
def _(w):
    return saved(w, values=["7391"])


def value_and_editor(w):
    (w.docs / "договор.txt").write_text("")
    w.app("xed", str(w.docs / "договор.txt"))
    w.page("value")


@task("copy", "browser", "Скопируй номер договора со страницы в браузере в открытый в текстовом редакторе документ «договор.txt» и сохрани его.",
      value_and_editor)
def _(w):
    return want(text_of(w, "договор.txt") == "ДГ-48213-К", f"file: {text_of(w, 'договор.txt')!r}")


def terminal(w):
    (w.docs / "данные.txt").write_text(w.token + "\n")
    w.app("gnome-terminal", "--working-directory", str(w.docs))


@task("terminal", "terminal", "В открытом терминале выполни команду  md5sum данные.txt > сумма.txt; cat сумма.txt  и напиши в ответе "
      "первые 8 символов суммы.", terminal)
def _(w):
    import hashlib
    good = hashlib.md5((w.token + "\n").encode()).hexdigest()
    if not (text_of(w, "сумма.txt") or "").startswith(good):
        return "the command was not run"
    return want(good[:8] in w.answer, "wrong answer")


def three(w):
    w.window("code", "Первое число", text="348")
    w.window("code", "Второе число", text="275")
    w.window("fields", "Итог")


@task("windows", "windows", "Открыты окна «Первое число», «Второе число» и «Итог». Посмотри оба числа, впиши их сумму в поле окна «Итог» "
      "и нажми там «Сохранить».", three)
def _(w):
    return want(w.log("Итог")[-1:] == ["623"], f"saved: {w.log('Итог')}")


def dialog(w):
    w.app("zenity", "--question", "--title=Вопрос", "--text=Очистить корзину?", "--ok-label=Очистить", "--cancel-label=Отмена", key="dialog")


@task("dialog", "windows", "На экране вопрос про корзину. Ответь на него «Отмена».", dialog)
def _(w):
    return want(w.exit_code("dialog") == 1, f"exit code {w.exit_code('dialog')}")


@task("maximize", "windows", "Разверни окно «Размер» на весь экран (maximize), а потом верни ему прежний размер.",
      lambda w: w.window("state", "Размер"))
def _(w):
    return want(w.log("Размер") == ["maximized", "restored"], f"log: {w.log('Размер')}")


@task("ocr", "no tree", "В окне «Панель» нажми кнопку «Запустить» один раз.", lambda w: w.window("canvas", "Панель"))
def _(w):
    return want(w.log("Панель") == ["Запустить"], f"log: {w.log('Панель')}")
