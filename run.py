import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / '.deps'))

if __name__ == '__main__':
    import os
    import db

    command = sys.argv[1] if len(sys.argv) > 1 else 'web'
    if command == 'worker':
        from worker import run
        try:
            run()
        except KeyboardInterrupt:
            print('Practice Desk worker stopped.')
        sys.exit(0)

    db.initialize()
    if command == 'demo':
        from demo import seed
        seed()
    elif command == 'web':
        import uvicorn
        uvicorn.run('app:app', host=os.getenv('HOST', '127.0.0.1'), port=int(os.getenv('PORT', '8000')))
    else:
        raise SystemExit('Choose web, worker or demo.')
