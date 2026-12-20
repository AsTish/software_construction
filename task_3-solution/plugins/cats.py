from conversion.plugins import FormatConversion

PLUGINS = [FormatConversion(source, 'CATS') for source in ('PCMS2', 'KRSU', 'EJUDGE')]
