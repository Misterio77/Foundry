const { AsyncLocalStorage } = require('node:async_hooks');
const { Socket } = require('node:net');
const { createInterface } = require('node:readline');

const output = new AsyncLocalStorage();
const exited = Symbol('exit');
const flags = ['BW_PRETTY', 'BW_QUIET', 'BW_RAW', 'BW_RESPONSE', 'BW_CLEANEXIT'];

function capture(stream) {
  return (chunk, encoding, callback) => {
    // Late log messages must never land in the next caller's response.
    output.getStore()?.[stream]?.push(Buffer.from(chunk, typeof encoding === 'string' ? encoding : undefined));
    const done = typeof encoding === 'function' ? encoding : callback;
    if (done) process.nextTick(done);
    return true;
  };
}

function commands(root) {
  return [root, ...root.commands.flatMap(commands)];
}

async function dispatch(program, tree, cli, { args, cwd, input }) {
  const home = process.cwd();
  const streams = { stdout: [], stderr: [] };
  process.exitCode = 0;
  cli.readStdin = async () => Buffer.from(input || '', 'base64').toString('utf8');
  try {
    if (cwd) process.chdir(cwd);
    await output.run(streams, () => program.parseAsync(args, { from: 'user' }));
  } catch (error) {
    if (error?.code?.startsWith('commander.')) process.exitCode = error.exitCode;
    else if (error !== exited) throw error;
  } finally {
    process.chdir(home);
    cli.readStdin = undefined;
    for (const key of flags) delete process.env[key];
    // Commander otherwise retains each subcommand's last arguments until its next invocation.
    for (const cmd of tree) if (cmd._savedState) cmd.restoreStateBeforeParse();
  }
  const result = { exit: process.exitCode };
  for (const key of ['stdout', 'stderr']) {
    result[key] = Buffer.concat(streams[key]).toString('base64');
    delete streams[key];
  }
  return result;
}

async function unlock({ unlockCommand, serviceContainer: services }, firstValueFrom, { op, secret, master }) {
  const account = await firstValueFrom(services.accountService.activeAccount$);
  if (!['password', 'unlock', 'enroll', 'forget'].includes(op)) throw Error();
  if (['unlock', 'enroll'].includes(op) && !/^[0-9a-f]{64}$/.test(secret)) throw Error();
  if (op === 'unlock') {
    await unlockCommand.setNewSessionKey();
    await services.unlockService.unlockWithPin(account.id, secret);
  } else {
    if (!master || !(await unlockCommand.run(master, {})).success) throw Error();
    if (op === 'enroll') await services.pinService.setPin(secret, 'BeforeFirstUnlock', account.id);
    if (op === 'forget') await services.pinService.unsetPin(account.id);
  }
  return { success: true };
}

module.exports = async (program, cli, sdk, firstValueFrom) => {
  const socket = new Socket({ fd: Number(process.argv[2]), readable: true, writable: true });
  const reserved = new Set(['login', 'logout', 'unlock', 'lock', 'config', 'serve']);
  program.commands = program.commands.filter(cmd => !reserved.has(cmd.name()));
  program.options = program.options.filter(opt => opt.long !== '--session');
  const tree = commands(program);
  for (const cmd of tree) cmd.exitOverride();
  process.stdout.write = capture('stdout');
  process.stderr.write = capture('stderr');
  process.exit = code => { process.exitCode = code; throw exited; };
  for (const key of flags) delete process.env[key];
  const lines = createInterface({ input: socket, crlfDelay: Infinity });
  for await (const line of lines) {
    const request = JSON.parse(line);
    let result;
    try {
      if (request.op === 'lock') result = { success: (await sdk.lockCommand.run()).success };
      else if (request.op) result = await unlock(sdk, firstValueFrom, request);
      else result = await dispatch(program, tree, cli, request);
    } catch {
      // Exceptions may include vault data. Discard this worker if dispatch didn't unwind cleanly.
      result = { success: false };
    }
    socket.write(JSON.stringify(result) + '\n');
    if (request.op === 'lock' || (!request.op && result.success === false)) break;
  }
  socket.end();
};
