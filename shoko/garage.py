"""Reviewed Garage lifecycle. Pure calculations: no network or workbook writes."""
import copy
import math
import re
import unicodedata
from openpyxl.formula import Tokenizer as ExcelTokenizer
from datetime import datetime
from openpyxl.utils import get_column_letter, column_index_from_string
from .storage import AppError
from .calculation import TARGET, cell, set_cell

class Tokenizer(ExcelTokenizer):
    # openpyxl recognizes LF whitespace but does not flush the preceding
    # operand on LF, emitting whitespace before that operand. Preserve order.
    TOKEN_ENDERS = ExcelTokenizer.TOKEN_ENDERS + '\n'


DATED = re.compile(r'^Гараж (\d{2}\.\d{2}\.\d{4})$')
LINK = re.compile(r"^='(Гараж \d{2}\.\d{2}\.\d{4})'!\$?([A-Z]+)\$?(\d+)$", re.I)
GUARDED_LINK = re.compile(r'''^=IF\(COUNT\('(Гараж \d{2}\.\d{2}\.\d{4})'!P(\d+):BC\2\)=0;(?:""|"-");'\1'!([A-Z]+)\2\)$''', re.I)
EMPTY_LINK = re.compile(r"""^=IF\(\s*('Гараж \d{2}\.\d{2}\.\d{4}'!\$?[A-Z]+\$?\d+)\s*=\s*""\s*[;,]\s*"([^"]{0,100})"\s*[;,]\s*\1\s*\)$""", re.I)
ERROR_LINK = re.compile(r"""^=IFERROR\(\s*('Гараж \d{2}\.\d{2}\.\d{4}'!\$?[A-Z]+\$?\d+)\s*[;,]\s*"([^"]{0,100})"\s*\)$""", re.I)
ERROR_VALUES = {'#DIV/0!', '#N/A', '#REF!', '#VALUE!', '#NUM!', '#NAME?', '#NULL!', '#ERROR!'}
SUMMARY = {10: 'N', 11: 'BE', 12: 'BF', 13: 'L', 14: 'BH', 15: 'BI'}
REQUIRED = ('Марка и модель', 'Год выпуска', 'Цена аренды 7 / 0', 'Тип топлива', 'КПП', 'Таксопарк')
BRANDS = {'volkswagen', 'skoda', 'kia', 'nissan', 'toyota', 'hyundai', 'chery', 'cherry', 'geely', 'haval', 'jac', 'faw'}

def latest_garage(names):
    dated = []
    for name in names:
        match = DATED.fullmatch(name)
        if match:
            try:
                dated.append((datetime.strptime(match[1], '%d.%m.%Y').date(), name))
            except ValueError:
                raise AppError(f'Неверная дата в названии листа «{name}».') from None
    return max(dated)[1] if dated else None


def managed_names(names, extra=()):
    from .calculation import PROSTOI, DRIVERS, GARAGE
    latest = latest_garage(names)
    wanted = {PROSTOI, DRIVERS, TARGET, GARAGE, *extra}
    if latest:
        wanted.add(latest)
    return [name for name in names if name in wanted]


def formula(value):
    return {'formula': value}


def formula_text(value):
    return value['formula'] if isinstance(value, dict) and set(value) == {'formula'} else value


def normalize_class(value):
    return re.sub(r'\s+', '', re.sub(r'\(\s*[кk]\s*\)', '', str(value), flags=re.I)).casefold()


def normalize_model(value):
    value = ' '.join(unicodedata.normalize('NFKC', str(value)).casefold().split())
    value = re.sub(r"\bcee['’‘`ʼ]d\b", 'ceed', value)
    value = re.sub(r'\s+[кk]$', '', value).strip()
    if value.startswith('kia k5 комфорт'):
        value = 'kia k5'
    parts = value.split(' ', 1)
    if parts[0] in BRANDS and len(parts) == 2:
        value = parts[1]
    return value


def car_key(row):
    klass, model, year = (str(cell(row, i)).strip() for i in range(3))
    return (normalize_class(klass), normalize_model(model), year) if klass and model and re.fullmatch(r'\d{4}', year) else None


def ignored(key):
    # Retained for the plan schema; source filters replace obsolete model skips.
    return False


def market_model(value):
    """Exact market identity: retain make and significant model/body suffixes."""
    value = ' '.join(unicodedata.normalize('NFKC', str(value)).casefold().split())
    value = re.sub(r"\bcee['’‘`ʼ]d\b", 'ceed', value)
    value = re.sub(r'\s+[кk]$', '', value).strip()
    # Existing reviewed aliases; never drop an arbitrary make or trim.
    if value == 'kia k5 комфорт':
        value = 'kia k5'
    if value.startswith('cherry '):
        value = 'chery ' + value[7:]
    return value


def own_park(value):
    text = unicodedata.normalize('NFKC', str(value)).casefold()
    text = re.sub(r'[\u200b-\u200f\ufeff]', '', text)
    return bool(re.search(r'(?<!\w)(?:авто[\s\-–—]*порт|a(?:u|v)to[\s\-–—]*port)(?!\w)', text))


def without_own_park(rows):
    headers=[str(v).strip() for v in rows[0]] if rows else []
    if headers.count('Таксопарк') != 1:
        # Use the same strict schema validation/error as the calculation.
        bot_offers(rows)
    column = headers.index('Таксопарк')
    return [rows[0]] + [row for row in rows[1:] if not own_park(cell(row, column))]


def competitor_columns(rows, validate=True):
    """Keep P:BC and calculation columns stable; append overflow after user data."""
    header = rows[0] if rows else []
    base = list(range(15, 55))
    if validate and any(not re.fullmatch(fr'Конкурент\s+{n}', str(cell(header,c)).strip(), re.I)
           for n,c in enumerate(base,1)):
        raise AppError('В шаблоне Гаража нужны колонки «Конкурент 1…40» в P:BC. Проверьте структуру.')
    extra = [(c,int(m[1])) for c,h in enumerate(header) if c >= 103
             and (m := re.fullmatch(r'Конкурент\s+(\d+)', str(h).strip(), re.I))]
    if extra:
        start=extra[0][0]
        if extra != [(start+i,41+i) for i in range(len(extra))]:
            raise AppError('Гараж: нарушена последовательность дополнительных колонок конкурентов.')
    return base + [c for c,n in extra]


def market_arguments(rows, number):
    cols=competitor_columns(rows)
    return f'P{number}:BC{number}' + (f';{get_column_letter(cols[40]+1)}{number}:{get_column_letter(cols[-1]+1)}{number}' if len(cols)>40 else '')


def market_prices(rows, row):
    return [cell(rows[row],c) for c in competitor_columns(rows,validate=False)]


def market_range_values(rows, row, arguments):
    allowed=set(competitor_columns(rows,validate=False))
    columns=[]
    for part in re.split('[;,]', arguments.replace('$','')):
        m=re.fullmatch(r'([A-Z]+)(\d+):([A-Z]+)(\d+)',part,re.I)
        if not m or int(m[2])!=row+1 or int(m[4])!=row+1:
            raise AppError('Неожиданный диапазон формулы рынка Гаража.')
        start,end=(column_index_from_string(m[i])-1 for i in (1,3))
        group=list(range(start,end+1))
        if not group or not set(group)<=allowed or set(group)&set(columns):
            raise AppError('Неожиданный диапазон формулы рынка Гаража.')
        columns.extend(group)
    return [cell(rows[row],c) for c in columns]


def expand_market(rows, prices):
    cols=competitor_columns(rows)
    wanted=max(len(cols), max(map(len, prices.values()),default=0))
    if wanted>len(cols):
        start=cols[40] if len(cols)>40 else max(103,max((len(r) for r in rows),default=0))
        # Existing unmanaged columns are never shifted or overwritten.
        for i in range(len(cols)-40,wanted-40):
            c=start+i
            if any(cell(row,c) not in ('',None) for row in rows):
                raise AppError('Гараж: место расширения конкурентов занято пользовательскими данными.')
            set_cell(rows,0,c,f'Конкурент {41+i}')
        cols=competitor_columns(rows)
    for r,values in prices.items():
        for i,c in enumerate(cols):
            set_cell(rows,r,c,values[i] if i<len(values) else '')
        # Tokenizer leaves quoted text and references to other sheets untouched.
        args=market_arguments(rows,r+1)
        for c,value in enumerate(rows[r]):
            if not isinstance(value,dict) or set(value)!={'formula'}:continue
            text=value['formula']
            counted=re.fullmatch(r'=COUNTIF\(([^()]+)\)(?:\+COUNTIF\(([^()]+)\))?',text,re.I)
            if counted:
                first=counted[1].split(';')
                # Two original arguments, or the rejected three-argument form
                # found during QA; overflow is never treated as a criterion.
                m=re.fullmatch(r'\$?P\$?(\d+):\$?([A-Z]+)\$?\1',first[0],re.I)
                if m and int(m[1])==r+1 and 16<=column_index_from_string(m[2])<=55:
                    if len(first)==3:
                        market_range_values(rows,r,first[1])
                    elif len(first)!=2:
                        raise AppError('Гараж: неподдерживаемый критерий COUNTIF.')
                    criterion=first[-1]
                    if counted[2]:
                        second=counted[2].split(';')
                        if len(second)!=2 or second[1]!=criterion:
                            raise AppError('Гараж: разные критерии счётчиков конкурентов.')
                        market_range_values(rows,r,second[0])
                    set_cell(rows,r,c,formula('='+ '+'.join(f'COUNTIF({area};{criterion})' for area in args.split(';'))))
                    continue
            tokens=Tokenizer(text).items
            # openpyxl collapses runs of spaces/newlines on repeated parsing.
            # Preserve the author's exact whitespace, as returned by Google.
            position=1
            for token in tokens:
                if token.type=='WHITE-SPACE':
                    end=position
                    while end<len(text) and text[end].isspace():end+=1
                    token.value=text[position:end]
                else:
                    end=position+len(token.value)
                    if text[position:end]!=token.value:
                        raise AppError(f'Гараж, {get_column_letter(c+1)}{r+1}: не удалось безопасно разобрать формулу.')
                position=end
            functions=[]
            for i,token in enumerate(tokens):
                if token.type=='FUNC':
                    if token.subtype=='OPEN':functions.append(token.value[:-1].upper())
                    elif token.subtype=='CLOSE':functions.pop()
                    continue
                if token.type!='OPERAND' or token.subtype!='RANGE':continue
                m=re.fullmatch(r'\$?P\$?(\d+):\$?([A-Z]+)\$?\1',token.value,re.I)
                if m and int(m[1])==r+1 and 16<=column_index_from_string(m[2])<=55:
                    if not functions or functions[-1] not in ('MIN','MAX','AVERAGE','COUNT','COUNTA','SUM'):
                        raise AppError(f'Гараж, {get_column_letter(c+1)}{r+1}: неподдерживаемая формула расширения рынка.')
                    token.value=args
                    if len(cols)>40 and i+2<len(tokens) and tokens[i+1].value in (';',','):
                        following=tokens[i+2]
                        if following.type=='OPERAND' and following.subtype=='RANGE' and re.fullmatch(fr'\$?{get_column_letter(cols[40]+1)}\$?{r+1}:\$?[A-Z]+\$?{r+1}',following.value,re.I):
                            tokens[i+1].value=following.value=''
                elif len(cols)>40 and re.fullmatch(fr'\$?{get_column_letter(cols[40]+1)}\$?{r+1}:\$?[A-Z]+\$?{r+1}',token.value,re.I):
                    # Existing union overflow is already included by the first range.
                    token.value=f'{get_column_letter(cols[40]+1)}{r+1}:{get_column_letter(cols[-1]+1)}{r+1}'
            text='='+''.join(t.value for t in tokens)
            set_cell(rows,r,c,formula(text))
    return cols


def scan_bot_offers(rows):
    if len(rows) < 2:
        raise AppError('Выгрузка Гаража пуст. Обновление заблокировано.')
    headers = [str(v).strip() for v in rows[0]]
    missing = [h for h in REQUIRED if h not in headers]
    if missing:
        raise AppError('В Выгрузка Гаража нет колонок: ' + ', '.join(missing))
    if any(headers.count(h) != 1 for h in REQUIRED):
        raise AppError('В Выгрузка Гаража повторяются обязательные заголовки. Выберите корректную выгрузку.')
    columns = {h: headers.index(h) for h in REQUIRED}
    if headers.count('Тариф') > 1:
        raise AppError('В Выгрузка Гаража повторяется заголовок «Тариф».')
    if 'Тариф' in headers:
        columns['Тариф'] = headers.index('Тариф')
    result, audit = [], []
    for n, row in enumerate(rows[1:], 2):
        v = {h: str(cell(row, c)).strip() for h, c in columns.items()}
        identity = (market_model(v['Марка и модель']), v['Год выпуска'])
        reason = ('Автопорт' if own_park(v['Таксопарк']) else
                  'не бензин' if v['Тип топлива'].casefold() != 'бензин' else
                  'не автомат' if 'автомат' not in v['КПП'].casefold() else
                  'нет цены 7/0' if not v['Цена аренды 7 / 0'] else '')
        audit.append((identity, reason))
        if reason:
            continue
        klass = normalize_class(v.get('Тариф', ''))
        # Accept currency and grouping spaces, never turn "1 500,50" into 150050.
        price = re.sub(r'\s+', '', v['Цена аренды 7 / 0']).replace('₽', '').replace('руб.', '').replace('руб', '').replace(',', '.')
        if not re.fullmatch(r'\d+(?:\.\d{1,2})?', price) or float(price) <= 0:
            raise AppError(f'Выгрузка Гаража, строка {n}: неверная цена аренды 7/0.')
        if not re.fullmatch(r'\d{4}', v['Год выпуска']):
            raise AppError(f'Выгрузка Гаража, строка {n}: неверный год выпуска.')
        result.append(((klass, identity[0], identity[1]), float(price)))
    return result, audit


def bot_offers(rows):
    return scan_bot_offers(rows)[0]



def match_garage_rows(template, csv_rows):
    competitor_columns(template)
    offers, audit = scan_bot_offers(csv_rows)
    cars, prices, matched, cleared, skipped = {}, {}, 0, 0, 0
    diagnostics = []
    for r, row in enumerate(template[1:], 1):
        key = car_key(row)
        if not key:
            continue
        if key in cars:
            raise AppError(f'Неоднозначные строки Гаража: {key[1]} / {key[2]}.')
        cars[key] = r
        identity = (market_model(cell(row, 1)), key[2])
        candidates = [(b,p) for b,p in offers if b[1:] == identity]
        values = sorted(p for b,p in candidates)
        reasons = {}
        raw_count = 0
        for source_identity, reason in audit:
            if source_identity == identity:
                raw_count += 1
                if reason:
                    reasons[reason] = reasons.get(reason, 0) + 1
        diagnostics.append(dict(row=r+1,model=str(cell(row,1)),year=key[2],
                                garage_class=key[0],source_classes=sorted({b[0] for b,p in candidates}),
                                matched=len(values),eligible_same_model_year=len(candidates),
                                raw_same_model_year=raw_count, excluded_reasons=reasons))
        prices[r] = values
        if ignored(key):
            skipped += 1
        elif values:
            matched += 1
        else:
            cleared += 1
    if not matched:
        raise AppError(f'Гараж: ни одного совпадения. В выгрузке {len(csv_rows) - 1} записей, после фильтров {len(offers)}, строк шаблона {len(cars)}. Обновление всей таблицы заблокировано; старые цены не изменены.')
    return dict(cars=cars, prices=prices, eligible=len(offers), matched=matched, cleared=cleared, ignored=skipped, diagnostics=diagnostics)


def comparison_before(plan):
    """Virtual baseline for names that are renamed/duplicated in the same batch."""
    before = dict(plan['before'], sheets=dict(plan['before']['sheets']))
    for op in plan.get('operations', []):
        source = plan['before']['sheets'][op['source']]
        before['sheets'][op['target']] = source
    return before


def _unique_archive(name, names):
    base = 'Гараж ' + DATED.fullmatch(name)[1].replace('.', '/') + ' (архив)'
    if base not in names:
        return base
    for n in range(2, 1000):
        candidate = base[:-1] + f' {n})'
        if candidate not in names:
            return candidate
    raise AppError('Не удалось выбрать свободное имя архива Гаража.')


def _number(value, address):
    if value in ('', None):
        return None
    if type(value) in (int, float) and math.isfinite(value):
        return value
    raise AppError(f'Гараж, {address}: для проверки формулы ожидалось число.')


def summary_value(rows, row, col, visiting=None, native=False, expression=None):
    """Evaluate only the existing summary formula grammar, never execute code."""
    address = f'{get_column_letter(col)}{row + 1}'
    value = cell(rows[row], col - 1)
    text = formula_text(value)
    if expression is not None:
        text, value = expression, formula(expression)
    if not isinstance(value, dict):
        if native and isinstance(text, str) and text in ERROR_VALUES:
            return text
        return _number(text, address)
    if native:
        guarded_market = re.fullmatch(r'=IF\(COUNT\(([^)]+)\)=0;"-";(.*)\)', text, re.I|re.S)
        if guarded_market:
            values=market_range_values(rows,row,guarded_market[1])
            if not any(type(v) in (int,float) for v in values):
                return '-'
            return summary_value(rows,row,col,visiting,native=True,expression='='+guarded_market[2])
    if native:
        guarded = re.fullmatch(r'=IFERROR\((.+)[;,]"(-|)"\)', text.upper().replace(' ', '').replace('$', ''))
        if guarded:
            computed = summary_value(rows, row, col, visiting, native=True, expression='=' + guarded[1])
            return guarded[2] if isinstance(computed, str) and computed in ERROR_VALUES else computed
    visiting = set() if visiting is None else set(visiting)
    if col in visiting:
        raise AppError(f'Циклическая формула Гаража: {address}.')
    visiting.add(col)
    text = text.upper().replace(' ', '').replace('$', '')
    match = re.fullmatch(r'=(MIN|MAX|AVERAGE|COUNTA)\(([^()]+)\)', text)
    if match and ':' in match[2]:
        values = market_range_values(rows,row,match[2])
        if match[1] == 'COUNTA':
            return sum(v not in ('', None) for v in values)
        numbers = [_number(v, address) for v in values if v not in ('', None)]
        if not numbers:
            return (0 if match[1] in ('MIN', 'MAX') else '#DIV/0!') if native else None
        return {'MIN': min, 'MAX': max, 'AVERAGE': lambda v: math.fsum(v) / len(v)}[match[1]](numbers)
    match = re.fullmatch(r'=AVERAGE\(([A-Z]+)(\d+)[;,]([A-Z]+)(\d+)\)', text)
    if match and int(match[2]) == row + 1 == int(match[4]):
        values = [summary_value(rows, row, column_index_from_string(match[i]), visiting, native=native) for i in (1, 3)]
        if native and any(isinstance(v, str) and v in ERROR_VALUES for v in values):
            return next(v for v in values if isinstance(v, str) and v in ERROR_VALUES)
        numbers = [v for v in values if v is not None]
        return math.fsum(numbers) / len(numbers) if numbers else ('#DIV/0!' if native else None)
    raise AppError(f'Неподдерживаемая формула Гаража: {address}. Обновление заблокировано.')


def prepare_garage(before, after, csv_rows, processing, update_links=True, archive_source=None):
    names = [s['properties']['title'] for s in before.get('metadata', {}).get('sheets', [])] or list(before['sheets'])
    source_name = latest_garage(names)
    if not source_name or source_name not in before['sheets']:
        raise AppError('Не найден датированный лист «Гараж ДД.ММ.ГГГГ». Нужен существующий шаблон Гаража.')
    source_date = datetime.strptime(DATED.fullmatch(source_name)[1], '%d.%m.%Y').date()
    if processing < source_date:
        raise AppError('Дата обработки раньше рабочего листа Гаража. Выберите копию таблицы за нужный период.')
    work_name = f'Гараж {processing:%d.%m.%Y}'
    source = before['sheets'][source_name]
    rows = copy.deepcopy(source['values'])
    raw = source.get('raw', rows)
    typed_formulas = {tuple(position) for position in source['formula_cells']} if 'formula_cells' in source else None
    for r, row in enumerate(raw):
        for c, value in enumerate(row):
            if isinstance(value, str) and value.startswith('=') and (typed_formulas is None or (r, c) in typed_formulas):
                set_cell(rows, r, c, formula(value.replace(f"'{source_name}'!", f"'{work_name}'!")))
    matches = match_garage_rows(source['values'], csv_rows)
    cars = matches['cars']
    matched, cleared, skipped = (matches[k] for k in ('matched', 'cleared', 'ignored'))
    comp = expand_market(rows, matches['prices'])
    operations = []
    if work_name != source_name:
        archive = _unique_archive(source_name, names)
        frozen = copy.deepcopy((archive_source or source)['values'])
        if before['mode'] == 'local' and any(isinstance(v, str) and v.startswith('=') and cell(frozen[r] if r < len(frozen) else [], c) == '' for r, row in enumerate(raw) for c, v in enumerate(row)):
            raise AppError('В локальном Гараже нет сохранённых результатов формул для архива. Пересчитайте копию в Excel или используйте Google-таблицу.')
        after[archive] = frozen
        operations = [dict(kind='archive', source=source_name, target=archive), dict(kind='rename', source=source_name, target=work_name)]
    after[work_name] = rows
    links, expected = 0, []
    empty_links = 0
    skipped_links, preserved = [], []
    target_raw = before['sheets'][TARGET].get('raw', before['sheets'][TARGET]['values'])
    target_formula_cells = before['sheets'][TARGET].get('formula_cells')
    target_formula_cells = set(map(tuple, target_formula_cells)) if target_formula_cells is not None else None
    for r, old_row in enumerate(before['sheets'][TARGET]['values'][1:], 1):
        key = car_key(old_row)
        if not key:
            continue
        mapped = cars.get(key)
        for col, source_col in SUMMARY.items():
            old = cell(target_raw[r] if r < len(target_raw) else [], col - 1)
            address = f'{get_column_letter(col)}{r + 1}'
            if not update_links:
                # We do not own J:O. Verify preserved entries, not guessed results.
                is_formula = isinstance(old, str) and old.startswith('=') and (target_formula_cells is None or (r, col - 1) in target_formula_cells)
                value = old.replace(f"'{source_name}'!", f"'{work_name}'!") if is_formula else old
                preserved.append(dict(sheet=TARGET, row=r + 1, col=col, value=value))
            def skip_dash(reason):
                skipped_links.append(dict(cell=address, reason=reason))
            if not update_links and isinstance(old, str) and (old.strip() == '-' or re.fullmatch(r'=\s*"-"\s*', old)):
                skip_dash('прочерк')
                continue
            link = LINK.fullmatch(old) if isinstance(old, str) else None
            guarded = GUARDED_LINK.fullmatch(old) if isinstance(old, str) else None
            empty_wrapper = EMPTY_LINK.fullmatch(old) if isinstance(old, str) else None
            error_wrapper = ERROR_LINK.fullmatch(old) if isinstance(old, str) else None
            dash_logic = not update_links and (
                (isinstance(old, str) and old.startswith('=') and re.search(r'"\s*-\s*"', old))
                or cell(old_row, col - 1) == '-')
            if not update_links and (empty_wrapper or error_wrapper):
                link = LINK.fullmatch('=' + (empty_wrapper or error_wrapper)[1])
            if guarded:
                link = LINK.fullmatch(f"='{guarded[1]}'!{guarded[3]}{guarded[2]}")
            if link:
                allowed_columns = {10: {'N'}, 11: {'BE', 'J'}, 12: {'BF'}, 13: {'L', 'BG'}, 14: {'BH'}, 15: {'BI'}}
                if link[1] != source_name or link[2].upper() not in allowed_columns[col]:
                    if dash_logic:
                        skip_dash('собственная формула с прочерком; другая ссылка или показатель')
                        continue
                    raise AppError(f'Предложение цен, {get_column_letter(col)}{r + 1}: ссылка на другой Гараж или показатель. Проверьте шаблон.')
                source_col = link[2].upper()
                source_row = int(link[3]) - 1
                # Preserve explicitly mapped variant rows only when model/year agree.
                linked_key = car_key(source['values'][source_row]) if 0 < source_row < len(source['values']) else None
                if not linked_key or linked_key[1:] != key[1:]:
                    if dash_logic:
                        skip_dash('собственная формула с прочерком; другое сопоставление модели')
                        continue
                    raise AppError(f'Предложение цен, {get_column_letter(col)}{r + 1}: модель/год не совпадают со ссылкой Гаража.')
            elif not update_links and (old is None or (isinstance(old, str) and not old.strip())):
                empty_links += 1
                continue  # Original importer leaves empty J:O cells untouched.
            elif not update_links:
                if dash_logic:
                    skip_dash('собственная формула, показывающая прочерк')
                    continue
                raise AppError(f'Предложение цен, {get_column_letter(col)}{r + 1}: неподдерживаемая формула или значение в J:O. Проверьте формулу связи с листом «{source_name}» внутри этой таблицы. Адрес сайта вводить не нужно; приложение не переписывает J:O.')
            elif mapped is not None:
                source_row = mapped
            else:
                continue
            count = sum(cell(rows[source_row], c) not in ('', None) for c in comp)
            if not update_links:
                try:
                    value = ('-' if ';"-";' in old else None) if guarded and not count else summary_value(rows, source_row, column_index_from_string(source_col), native=True)
                except AppError:
                    if not dash_logic:
                        raise
                    skip_dash('собственная формула с прочерком; результат не вычисляется приложением')
                    continue
                if empty_wrapper and value in ('', None):
                    value = empty_wrapper[2]
                if error_wrapper and isinstance(value, str) and value in ERROR_VALUES:
                    value = error_wrapper[2]
            else:
                value = summary_value(rows, source_row, column_index_from_string(source_col)) if count else (0 if col == 10 else None)
            # IFERROR makes no-offer rows blank, while count remains numeric zero.
            reference = f"'{work_name}'!{source_col}{source_row + 1}"
            expression = '=' + reference if col == 10 else f'=IF(COUNT(\'{work_name}\'!P{source_row + 1}:BC{source_row + 1})=0;"";{reference})'
            if update_links:
                set_cell(after[TARGET], r, col - 1, formula(expression))
            expected.append(dict(sheet=TARGET, row=r + 1, col=col, value='' if value is None else value))
            links += 1
    if not links and update_links:
        raise AppError('Не удалось связать Гараж с J:O листа «Предложение цен». Обновление заблокировано.')
    archived_errors = sum(isinstance(v, str) and v.startswith(('#DIV/0!', '#N/A', '#REF!', '#VALUE!', '#NUM!', '#NAME?', '#NULL!', '#ERROR!')) for row in source['values'] for v in row) if operations else 0
    return dict(operations=operations, garage=dict(sheet=work_name, csv_rows=len(csv_rows) - 1, eligible=matches['eligible'], capacity=len(comp), max_offers=max(map(len,matches['prices'].values()),default=0), model_diagnostics=matches['diagnostics'], matched=matched, cleared=cleared, ignored=skipped, links=links, empty_links=empty_links, skipped_links=skipped_links, archived_errors=archived_errors), derived=expected, preserved=preserved)
