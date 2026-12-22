"""Выбор прототипов: какой слайд шаблона станет каким слайдом результата."""


def _quality(s):
    return (s.has_title() * 50 + min(s.capacity(), 600) / 10
            + (s.role == "content") * 30 - s.complex * 60 - (not s.slots) * 200)


def _title_score(s):
    return ((s.role == "title") * 100 + (s.index == 0) * 40 + s.has_title() * 60
            - s.capacity() / 50 - s.complex * 60)


def _final_score(s, title):
    return (s.has_title() * 50 + (s.capacity() >= 80) * 120 + (s.role == "closing") * 60
            + min(s.capacity(), 400) / 20 - (s is title) * 40 - s.complex * 60)


def plan(infos, count):
    """Возвращает список (роль, SlideInfo) длиной ровно count (None = авто)."""
    count = count or len(infos)
    agenda = next((s for s in infos if s.role == "agenda"), None)
    if count == len(infos):
        chosen = list(infos)                       # сценарий 1: порядок сохраняется
    elif count == 1:
        chosen = [max([s for s in infos if s is not agenda] or infos, key=_quality)]
    else:
        title = max(infos, key=_title_score)
        final = max(infos, key=lambda s: _final_score(s, title))
        need = count - 2
        use_agenda = agenda not in (None, title, final) and need >= 2
        need -= use_agenda                         # содержание — максимум один раз
        rest = [s for s in infos if s not in (title, final, agenda)]
        pool = ([s for s in rest if s.role == "content" and s.capacity() > 0]
                or [s for s in rest if s.slots]
                or [s for s in infos if s.capacity() > 0]
                or [title])
        if len(pool) >= need:                      # сценарий 3: лучшие, в исходном порядке
            best = sorted(pool, key=_quality, reverse=True)[:need]
            middle = sorted(best, key=lambda s: s.index)
        else:                                      # сценарий 2: прототипы повторяются по кругу
            middle = [pool[i % len(pool)] for i in range(need)]
        chosen = [title, *([agenda] if use_agenda else []), *middle, final]

    n = len(chosen)
    if n == 1:
        roles = ["single"]
    elif n == 2:
        roles = ["title", "conclusion"]
    else:
        roles = ["title"] + ["content"] * (n - 2) + ["conclusion"]
    if count > 2:
        roles = ["agenda" if s.role == "agenda" and 0 < i < n - 1 else r
                 for i, (r, s) in enumerate(zip(roles, chosen))]
    return list(zip(roles, chosen))
