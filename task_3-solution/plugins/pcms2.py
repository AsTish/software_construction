from conversion.plugins import FormatConversion

PLUGINS = [FormatConversion(source, 'PCMS2') for source in ('KRSU', 'CATS', 'EJUDGE')]
