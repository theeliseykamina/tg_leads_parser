#!/usr/bin/env python

import argparse
from app.export_service import CandidateExporter


def main():
    parser = argparse.ArgumentParser(description="Экспорт кандидатов в TSV")
    
    parser.add_argument(
        "--sanitize", "-s",
        action="store_true",
        help="Санитизировать PII (username, sender_id, телефоны, email)"
    )
    
    parser.add_argument(
        "--dedup", "-d",
        action="store_true",
        help="Дедуплицировать по авторам (один автор = одна строка)"
    )
    
    parser.add_argument(
        "--authors", "-a",
        action="store_true",
        help="Экспортировать сводку по авторам вместо сообщений"
    )
    
    parser.add_argument(
        "--all",
        action="store_true",
        help="Экспортировать все записи, не только из последнего прогона"
    )
    
    parser.add_argument(
        "--days",
        type=int,
        default=7,
        help="За сколько дней экспортировать (по умолчанию: 7)"
    )
    
    parser.add_argument(
        "--limit",
        type=int,
        default=5000,
        help="Максимальное количество записей (по умолчанию: 5000)"
    )
    
    parser.add_argument(
        "--run-id",
        type=int,
        default=None,
        help="ID конкретного прогона (по умолчанию: последний)"
    )
    
    parser.add_argument(
        "--out-dir", "-o",
        type=str,
        default=None,
        help="Директория для экспорта (по умолчанию: ./exports)"
    )
    
    args = parser.parse_args()
    
    exporter = CandidateExporter()
    
    if args.authors:

        exporter.export_authors_summary(
            out_dir=args.out_dir,
            days=args.days,
            limit=args.limit,
            sanitize=args.sanitize,
        )
    else:

        run_id = args.run_id if args.run_id else ("manual" if args.all else "LAST")
        only_new = not args.all
        
        exporter.export_tsv(
            out_dir=args.out_dir,
            run_id=run_id,
            days=args.days,
            limit=args.limit,
            only_new=only_new,
            sanitize=args.sanitize,
            deduplicate=args.dedup,
        )


if __name__ == "__main__":
    main()
