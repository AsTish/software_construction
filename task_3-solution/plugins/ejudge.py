from conversion.plugins import FormatConversion

PLUGINS = [FormatConversion(source, 'EJUDGE') for source in ('PCMS2', 'KRSU', 'CATS')]
