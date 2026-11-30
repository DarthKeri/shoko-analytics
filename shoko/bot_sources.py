"""Read manual Garage exports; never save or modify the supplied workbook."""
from itertools import islice
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from .adapters import MAX_CELLS, read_csv, readable, scalar
from .garage import REQUIRED
from .storage import AppError


def read_garage_export(path):
    path = readable(path, {'.csv', '.xlsx'})
    if path.suffix.lower() == '.csv':
        return read_csv(path)
    if path.stat().st_size > 30 * 1024 * 1024:
        raise AppError('Выгрузка Гаража превышает 30 МБ.')
    try:
        with path.open('rb') as stream:
            book = load_workbook(stream, read_only=True, data_only=False)
            try:
                if 'Объявления' not in book.sheetnames:
                    raise AppError('В Excel не найден лист «Объявления». Выберите исходную выгрузку бота.')
                sheet = book['Объявления']
                if (sheet.max_row or 0) * (sheet.max_column or 0) > MAX_CELLS:
                    raise AppError('Лист «Объявления» слишком большой (более 2 млн ячеек).')
                iterator = sheet.iter_rows()
                prefix = list(islice(iterator, 20))
                candidates = []
                for number, row in enumerate(prefix, 1):
                    labels = [str(c.value).strip() if c.value is not None else '' for c in row]
                    if set(REQUIRED) <= set(labels):
                        candidates.append((number, labels))
                if len(candidates) != 1:
                    if candidates:
                        raise AppError('Лист «Объявления»: несколько строк заголовков. Проверьте выгрузку.')
                    raise AppError('Лист «Объявления»: в первых 20 строках не найдены заголовки: ' + ', '.join(REQUIRED) + '.')
                header_row, headers = candidates[0]
                while headers and not headers[-1]:
                    headers.pop()
                if any(not h for h in headers) or len(set(headers)) != len(headers):
                    raise AppError('Лист «Объявления»: пустые или повторяющиеся заголовки.')
                result = [headers]
                from itertools import chain
                for number, row in enumerate(chain(prefix[header_row:], iterator), header_row + 1):
                    if not any(c.value is not None for c in row):
                        continue
                    if any(c.value is not None for c in row[len(headers):]):
                        raise AppError(f'Лист «Объявления», строка {number}: есть данные без заголовка.')
                    values = []
                    for column, c in enumerate(row[:len(headers)], 1):
                        if c.data_type in ('f', 'e'):
                            raise AppError(f'Лист «Объявления», {get_column_letter(column)}{number}: формула или ошибка вместо исходного значения. Выгрузите файл из бота заново.')
                        value = scalar(c.value)
                        values.append(str(int(value)) if type(value) is float and value.is_integer() else str(value))
                    values.extend([''] * (len(headers) - len(values)))
                    if values == headers:
                        raise AppError(f'Лист «Объявления», строка {number}: повторная строка заголовков.')
                    result.append(values)
                if len(result) < 2:
                    raise AppError('Лист «Объявления» не содержит объявлений.')
                return result
            finally:
                book.close()
    except AppError:
        raise
    except PermissionError:
        raise AppError(f'Нет доступа к {path.name}.') from None
    except Exception:
        raise AppError(f'Не удалось прочитать {path.name}. Проверьте формат XLSX и целостность выгрузки.') from None
