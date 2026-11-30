"""Confirmed native row moves: write at original coordinates, then move whole rows."""
import copy
import re
from openpyxl.formula.tokenizer import Tokenizer
from .calculation import TARGET, cell
from .docx_rules import model_key, target_rows
from .garage import normalize_class
from .storage import AppError


def permutation(size, moves):
    order = list(range(size))
    for move in moves:
        source, destination = move['source_row'] - 1, move['destination_row'] - 1
        if not 0 <= destination < source < size:
            raise AppError('Некорректный перенос строки. Подготовьте обновление заново.')
        order.insert(destination, order.pop(source))
    return order


def remap_formula(text, context, mapping):
    """Remap real A1 operands only; strings, whole columns and other sheets survive."""
    if not isinstance(text, str) or not text.startswith('='):
        return text
    try:
        tokens = Tokenizer(text).items
        for token in tokens:
            if token.type != 'OPERAND' or token.subtype != 'RANGE':
                continue
            value = token.value
            prefix, ref = value.rsplit('!', 1) if '!' in value else ('', value)
            sheet = prefix[1:-1].replace("''", "'") if prefix.startswith("'") else prefix
            if (sheet or context) != TARGET:
                continue
            if re.fullmatch(r'\$?[A-Z]{1,3}:\$?[A-Z]{1,3}', ref, re.I):
                continue
            if re.fullmatch(r'[\w.]+', ref, re.UNICODE) and not re.fullmatch(r'[A-Z]{1,3}\d+', ref, re.I):
                continue  # LET variables and named ranges are not A1 cell addresses.
            if re.fullmatch(r'\$?\d+:\$?\d+', ref):
                token.value = (prefix + '!' if prefix else '') + re.sub(r'\d+', lambda m: str(mapping.get(int(m[0]), int(m[0]))), ref)
                continue
            if not re.fullmatch(r'\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?', ref, re.I):
                raise ValueError('unsupported row reference')
            ref = re.sub(r'(\$?[A-Z]{1,3}\$?)(\d+)',
                         lambda m: m[1] + str(mapping.get(int(m[2]), int(m[2]))), ref, flags=re.I)
            token.value = (prefix + '!' if prefix else '') + ref
        return '=' + ''.join(token.value for token in tokens)
    except Exception:
        raise AppError(f'Лист «{context}»: формула не поддерживает безопасный перенос строк. Обновление не начато.') from None


def plan_layout(before, after):
    """Move the two reviewed models inside existing class blocks, never past totals."""
    if TARGET not in after:
        return [], []
    rows = copy.deepcopy(after[TARGET])
    raw = before['sheets'][TARGET].get('raw', [])
    footer = next((i for i, row in enumerate(rows) if str(cell(row, 0)).casefold().startswith('цветовая легенда')), None)
    # A flat table without a footer has no detached model section to repair.
    if footer is None:
        return [], []
    from .model_rows import POLO, TENET, MODELS
    anchors = {POLO: model_key('Volkswagen Polo K', 2018), TENET: model_key('Chery Tiggo 7 Pro Max', 2024)}
    moves, subtotals = [], {}
    for key in (POLO, TENET):
        indices = target_rows(rows)
        if key not in indices:
            continue
        source = indices[key]
        klass = normalize_class(MODELS[key][0])
        start = next((i for i, row in enumerate(rows[:footer])
                      if i != source and model_key(str(cell(row, 1)), cell(row, 2)) in indices
                      and normalize_class(cell(row, 0)) == klass), None)
        if start is None:
            raise AppError(f'Не найден основной блок «{MODELS[key][0]}» для модели «{MODELS[key][1]}».')
        end = start
        while end < footer and end in indices.values() and normalize_class(cell(rows[end], 0)) == klass:
            end += 1
        if start <= source < end:
            continue
        destination = indices.get(anchors[key], end - 1)
        if not start < destination < end:
            destination = end - 1
        if not start < destination < end or source <= destination:
            raise AppError('Не удалось выбрать место внутри блока моделей; итоги не изменены.')
        moves.append(dict(sheet=TARGET, source_row=source + 1, destination_row=destination + 1,
                          model=MODELS[key][1], year=MODELS[key][2], klass=MODELS[key][0]))
        # Keep the original coordinates of the subtotal for post-write verification.
        order = permutation(len(rows), moves[:-1])
        subtotals[klass] = order[end]
        rows.insert(destination, rows.pop(source))
        footer = next(i for i, row in enumerate(rows) if str(cell(row, 0)).casefold().startswith('цветовая легенда'))
    if not moves:
        return [], []
    size = max(before['sheets'][TARGET]['rows'], len(after[TARGET]))
    order = permutation(size, moves)
    forward = {old + 1: new + 1 for new, old in enumerate(order)}
    for name, sheet in before['sheets'].items():
        cells = sheet.get('formula_cells')
        for r, row in enumerate(sheet.get('raw', [])):
            for c, text in enumerate(row):
                if isinstance(text, str) and text.startswith('=') and (cells is None or [r, c] in cells):
                    remap_formula(text, name, forward)
    for merge in before['sheets'][TARGET].get('merges', []):
        if merge['endRowIndex'] - merge.get('startRowIndex', 0) > 1:
            if any(merge.get('startRowIndex', 0) <= m['source_row'] - 1 < merge['endRowIndex'] for m in moves):
                raise AppError('Перемещаемая модель входит в вертикальное объединение ячеек.')
    checks = []
    columns = {'H': 7, 'P': 15, 'Q': 16, 'R': 17, 'S': 18, 'U': 20, 'W': 22, 'Y': 24, 'AB': 27}
    original_rows = after[TARGET]
    original_footer = next(i for i, row in enumerate(original_rows) if str(cell(row, 0)).casefold().startswith('цветовая легенда'))
    for klass, subtotal in [*subtotals.items(), (None, original_footer)]:
        for letter, col in columns.items():
            expression = cell(raw[subtotal] if subtotal < len(raw) else [], col)
            supported = (isinstance(expression, str) and
                         (re.fullmatch(r'=SUM\(' + letter + r'\d+:' + letter + r'\d+\)', expression, re.I)
                          or klass is None and re.fullmatch(r'=' + letter + r'\d+(?:\+' + letter + r'\d+)+', expression, re.I)))
            if not supported:
                continue
            values = [cell(row, col) for row in original_rows[1:] if re.fullmatch(r'\d{4}', str(cell(row, 2)))
                      and (klass is None or normalize_class(cell(row, 0)) == klass)]
            if any(v not in ('', None) and type(v) not in (int, float) for v in values):
                raise AppError('Для сверки итогов блока нужны числовые значения. Обновите состав и простои.')
            checks.append(dict(sheet=TARGET, row=subtotal + 1, col=col + 1, value=sum(v for v in values if type(v) in (int, float))))
    return moves, checks


def normalized_result(plan, result):
    """Undo native coordinates in the verification view, never in the spreadsheet."""
    moves = plan.get('row_moves', [])
    if not moves:
        return result
    value = copy.deepcopy(result)
    sheet = value['sheets'][TARGET]
    size = max(sheet['rows'], len(plan['after'][TARGET]))
    order = permutation(size, moves)
    inverse = {new + 1: old + 1 for new, old in enumerate(order)}
    forward = {old + 1: new + 1 for new, old in enumerate(order)}
    original = list(range(size))
    for move in moves:
        source = original.pop(move['source_row'] - 1)
        original.insert(move['destination_row'] - 1, source)
        actual = sheet['values'][forward[source + 1] - 1]
        if model_key(str(cell(actual, 1)), cell(actual, 2)) != model_key(move['model'], move['year']):
            raise AppError('Перенос модели не подтверждён: ' + move['model'])
    for name, item in value['sheets'].items():
        if name == TARGET:
            for field in ('raw', 'values'):
                source = item[field]
                reordered = [[] for _ in range(size)]
                for new, row in enumerate(source):
                    reordered[order[new]] = row
                while reordered and not reordered[-1]:
                    reordered.pop()
                item[field] = reordered
            if 'formula_cells' in item:
                item['formula_cells'] = [[inverse[r + 1] - 1, c] for r, c in item['formula_cells']]
            for merge in item.get('merges', []):
                merge['startRowIndex'] = inverse[merge.get('startRowIndex', 0) + 1] - 1
                merge['endRowIndex'] = inverse[merge['endRowIndex']]
        formula_cells = item.get('formula_cells')
        for r, row in enumerate(item.get('raw', [])):
            for c, text in enumerate(row):
                if isinstance(text, str) and text.startswith('=') and (formula_cells is None or [r, c] in formula_cells):
                    row[c] = remap_formula(text, name, inverse)
    return value
