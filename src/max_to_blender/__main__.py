import argparse
import json
import logging
from pathlib import Path
import sys
from .paths import load_settings, state_root, write_json
from . import diagnostics, installation


def execute():
    parser=argparse.ArgumentParser(description='Max → Blender Queue')
    parser.add_argument('--gui-smoke',metavar='REPORT')
    parser.add_argument('--state-dir',help='Use an alternate state directory')
    sub=parser.add_subparsers(dest='command')
    cli=sub.add_parser('convert',help='Convert files without opening a GUI or Blender window')
    cli.add_argument('sources',nargs='+')
    cli.add_argument('--output',default='')
    cli.add_argument('--recursive',action='store_true')
    cli.add_argument('--no-group-fix',action='store_true')
    cli.add_argument('--no-preview',action='store_true')
    cli.add_argument('--timeout',type=int)
    cli.add_argument('--config')
    diag=sub.add_parser('diagnose',help='Detect software and optionally export a diagnostic ZIP')
    diag.add_argument('--export',metavar='ZIP')
    args=parser.parse_args()
    location=Path(args.state_dir) if args.state_dir else state_root()
    if args.gui_smoke:
        location=Path(args.gui_smoke).resolve().parent/'gui-smoke-state'
    logger=diagnostics.setup_logging(location)
    if args.gui_smoke:
        from .gui import smoke_test
        smoke_test(args.gui_smoke); return 0
    if args.command in ('convert','diagnose'):
        from .runner import discover,convert_one
        config=load_settings(location)
        if args.command=='convert' and args.config:
            with open(args.config,encoding='utf-8-sig') as stream:config.update(json.load(stream))
        scan=installation.scan_installations(config)
        write_json(location/'discovery.json',scan)
        config=installation.apply_recommendations(config,scan)
        logger.info('CLI_DISCOVERY %s',json.dumps(scan,ensure_ascii=False))
        if args.command=='diagnose':
            print(json.dumps(scan,ensure_ascii=False,indent=2))
            if args.export:
                from .queue_model import QueueStore
                from dataclasses import asdict
                store=QueueStore(location/'queue.json')
                try:store.load()
                except Exception:logger.exception('QUEUE_DIAGNOSE_READ_FAILED')
                diagnostics.export_bundle(args.export,location,config,[asdict(j) for j in store.jobs])
            return 0
        config.update(output=args.output,preview=not args.no_preview,fix_group_offsets=not args.no_group_fix,
                      _state_dir=str(location))
        if args.timeout:config['timeout_seconds']=args.timeout
        sources=discover(args.sources,args.recursive)
        if not sources:raise ValueError('指定目录中没有 .max 文件。')
        failed=0
        for source in sources:
            try:
                result=convert_one(source,config,event=lambda **data:print(json.dumps(data,ensure_ascii=False),flush=True))
                print(json.dumps(result,ensure_ascii=False),flush=True)
            except Exception as error:
                logger.exception('CLI_CONVERSION_FAILED source=%s',source)
                failed+=1; print(str(error),file=sys.stderr)
        return 1 if failed else 0
    from .gui import main as gui_main
    gui_main(location)
    return 0


def main():
    for stream in (sys.stdout,sys.stderr):
        if stream and hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8',errors='replace')
    try:
        return execute()
    except Exception as error:
        logger=logging.getLogger('max_to_blender')
        if not logger.handlers:
            logger=diagnostics.setup_logging(state_root())
        logger.exception('APPLICATION_FAILED')
        if sys.stderr:
            print(str(error),file=sys.stderr)
        elif 'convert' not in sys.argv and 'diagnose' not in sys.argv and '--gui-smoke' not in sys.argv:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,str(error)+'\n诊断记录：'+str(state_root()/'diagnostics'),'Max → Blender',16)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
