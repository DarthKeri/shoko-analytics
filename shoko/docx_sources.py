"""Read-only inputs for the approved DOCX/RTF operations."""
import re
from datetime import timedelta
from pathlib import Path
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from .adapters import read_excel, readable
from .docx_rules import action_counts, price_table, price_notes
from .docx_rules import fleet_by_model as fleet_day
from .storage import AppError


def expanded(path, moment):
    try:
        return path.format(year=moment.year, yy=f'{moment.year%100:02d}', month=f'{moment.month:02d}')
    except (KeyError, ValueError, IndexError):
        raise AppError('Неверный шаблон пути. Допустимы {year}, {yy} и {month}.') from None


def monthly_template(path):
    """Infer month/year masks in the filename and matching dated parent folders."""
    if not path:
        return path
    parts = re.split(r'([\\/])', path)
    name = parts[-1]
    match = re.fullmatch(r'(Начисление_)(\d{2})-(\d{2})(\.xlsx)', name, re.I)
    if match:
        month, yy = match[2], match[3]
        parts[-1] = match[1] + '{month}-{yy}' + match[4]
    elif re.fullmatch(r'Начисление_\{month\}-\{yy\}\.xlsx', name, re.I):
        # Old saves masked only the filename. Infer its date from the closest folder.
        folder = next((part for part in reversed(parts[:-1]) if re.fullmatch(r'\d{2}-\d{2}', part)), None)
        if not folder:
            return path
        month, yy = folder.split('-')
    else:
        return path
    for i in range(0, len(parts)-1, 2):
        if parts[i] == month + '-' + yy:
            parts[i] = '{month}-{yy}'
        elif parts[i] == '20' + yy:
            parts[i] = '{year}'
    return ''.join(parts)


def monthly_path(config, moment, processing):
    current = processing - timedelta(days=1)
    template = monthly_template(config.get('drivers', ''))
    historical = (moment.year, moment.month) != (current.year, current.month)
    previous = monthly_template(config.get('drivers_previous', ''))
    # A separate history folder is optional. Otherwise use the main month mask.
    source = (previous or (template if '{' in template else '')) if historical else template
    expected = f'Начисление_{moment:%m-%y}.xlsx'
    if not source:
        raise AppError(f'Нет начислений за {moment:%d.%m.%Y}. Нужен файл «{expected}» в папке начислений; операция не запущена.')
    path = expanded(source, moment)
    if historical and Path(path).resolve() == Path(expanded(template, current)).resolve():
        raise AppError(f'Для {moment:%d.%m.%Y} нужен отдельный файл «{expected}» за предыдущий месяц.')
    try:
        return str(readable(path, {'.xlsx'}))
    except AppError as exc:
        raise AppError(f'Начисления за {moment:%d.%m.%Y}: нужен «{Path(path).name}». {exc}') from None


def sheet_names(path):
    readable(path, {'.xlsx'})
    try:
        workbook = load_workbook(path, read_only=True)
        try:
            return workbook.sheetnames
        finally:
            workbook.close()
    except Exception:
        raise AppError(f'Не удалось открыть Excel «{Path(path).name}».') from None


def prices(config, processing):
    path = expanded(config.get('prices', ''), processing)
    if not path:
        raise AppError('Выберите «Приказ_цены_2026.xlsx» в настройках файлов.')
    name = sheet_names(path)[0]
    rows = read_excel(path, name, 10_000, 32)
    parsed = price_table(rows)
    new, current = (get_column_letter(c + 1) for c in parsed['columns'])
    columns = (f'A/B/C — модель/год/признак, {new} → F, {current} → G'
               if parsed['layout'] == 'split' else 'строки 9–73, C → F, B → G')
    detail = f'Приказ цен: первый лист «{name}», {columns}; распознано моделей: {len(parsed["values"])}.'
    return rows, [path], ' '.join([detail] + price_notes(rows))


def actions(config, processing):
    moment = processing - timedelta(days=1)
    path = monthly_path(config, moment, processing)
    names = sheet_names(path)
    day = str(moment.day) if str(moment.day) in names else f'{moment.day:02d}'
    try:
        rows = read_excel(path, day, 100_000, 41, strict_shape=False)
        counts, known = action_counts(rows)
    except AppError as exc:
        raise AppError(f'Начисления за {moment:%d.%m.%Y}, файл «{Path(path).name}», лист «{day}»: {exc}') from None
    return rows, [path], (f'За {moment:%d.%m.%Y}: файл «{Path(path).name}», лист «{day}», AM/AO/H: колонки и данные проверены; '
                          f'строк по справочнику: {known}, с непустым H: {sum(counts.values())}.')


def fleet(config, processing):
    moments = [processing - timedelta(days=n) for n in (1, 8, 15)]
    matrices = {}; result = []; paths = []
    resolved = [monthly_path(config,moment,processing) for moment in moments]
    for moment,path in zip(moments,resolved):
        if path not in matrices:
            matrices[path] = read_excel(path, 'Кол_состав', 100_000, 291, strict_shape=False)
            paths.append(path)
        try:
            result.append(fleet_day(matrices[path], moment.day))
        except AppError as exc:
            raise AppError(f'Начисления за {moment:%d.%m.%Y}, «{Path(path).name}», лист «Кол_состав»: {exc}') from None
    detail = 'Кол_состав: проверены даты ' + ', '.join(m.strftime('%d.%m.%Y') for m in moments) + '; файлы: ' + ', '.join(Path(path).name for path in paths) + '; поиск модели и года по содержимому, без объединения обычных и каршеринговых машин.'
    return result, paths, detail
