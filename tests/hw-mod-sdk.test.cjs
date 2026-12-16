const test = require('node:test');
const assert = require('node:assert/strict');
const {createSdk, VERSION, GAME} = require('../core/hw-mod-sdk.js');

function fakeWin(extra) {
  return Object.assign({console: {log() {}}}, extra || {});
}

test('event bus on/off/wrap and mods getter', () => {
  const win = fakeWin({HW_MOD_CATALOG: [{id: 'hello-hw-mod', name: 'Hello', web: ['main.js']}]});
  const sdk = createSdk(win, {autostart: false});
  assert.equal(sdk.version, VERSION);
  assert.equal(sdk.game, GAME);
  assert.deepEqual(sdk.mods, win.HW_MOD_CATALOG);
  const seen = [];
  function onSession(s) { seen.push(s); }
  sdk.on('session', onSession);
  sdk.emit('session', {ok: 1});
  sdk.off('session', onSession);
  sdk.emit('session', {ok: 2});
  assert.deepEqual(seen, [{ok: 1}]);
  const obj = {n: 0, inc() { this.n += 1; return this.n; }};
  assert.equal(sdk.wrap(obj, 'inc', function (original, args) {
    original.apply(this, args);
    return this.n * 10;
  }), true);
  assert.equal(obj.inc(), 10);
});

test('scan emits boot, session, tick, death, restart, and finish', () => {
  const renderer = {render(value) { return value; }};
  const session = {
    isMenu: false,
    isEditorTest: false,
    m_world: {},
    containerSprite: {},
    iteration: 5,
    character: {dead: false},
    replayData: {completed: false},
  };
  const win = fakeWin();
  const sdk = createSdk(win, {autostart: false});
  sdk.state = {rootApp: {renderer}, currentSession: session};
  const events = [];
  ['boot', 'session', 'tick', 'death', 'restart', 'finish'].forEach((name) => {
    sdk.on(name, () => events.push(name));
  });
  sdk.scan();
  assert.deepEqual(events, ['boot', 'session']);
  assert.equal(sdk.session(), session);
  assert.equal(sdk.character(), session.character);
  assert.equal(sdk.world(), session.m_world);
  assert.equal(renderer.render('ok'), 'ok');
  assert.ok(events.includes('tick'));
  session.character.dead = true;
  sdk.scan();
  assert.ok(events.includes('death'));
  session.iteration = 1;
  session.character.dead = false;
  sdk.scan();
  assert.ok(events.includes('restart'));
  session.replayData.completed = true;
  sdk.scan();
  assert.ok(events.includes('finish'));
});

test('pixi() and state come from require without exposing ids to the caller', () => {
  function Container() {}
  function Sprite() {}
  const Texture = {from() {}};
  function Rectangle() {}
  function Graphics() {}
  Graphics.prototype.drawPolygon = function () {};
  Graphics.prototype.beginFill = function () {};
  const state = {rootApp: {renderer: {render() {}}}, currentSession: null, totalCharacters: 11};
  const pixiRaw = {mcf: Container, kxk: Sprite, gPd: Texture, M_G: Rectangle, WpD: {TextureCache: {}}, Gfx: Graphics};
  const sdk = createSdk(fakeWin(), {autostart: false});
  sdk.require = (id) => {
    if (id === 29552) return {w: state};
    if (id === 99430) return pixiRaw;
    return null;
  };
  sdk.scan();
  assert.equal(sdk.state, state);
  const pixi = sdk.pixi();
  assert.equal(pixi.Container, Container);
  assert.equal(pixi.Sprite, Sprite);
  assert.equal(pixi.raw, pixiRaw);
  assert.equal(typeof pixi.Graphics, 'function');
});

test('1.99.3 compatibility preserves native modules, writable state and native hook dispatch', () => {
  class Container { addChild(){} }
  class Sprite {} class AnimatedSprite {} class Texture {} class Matrix {} class Rectangle {} class Graphics {}
  class Display {}
  class Controller { constructor(){this.$$EM=this.$$Wsy.bind(this);} $$Wsy(){return 'native';} }
  class Body { constructor(){this.$$WR=false;} $$K(){return {x:2,y:3};} }
  const game={mainMenu:{},$$wN(id){return id;}};
  const state={$$cj:'1.99.3',$$A:null,$$hW:11,$$wz:1,$$tk:{renderer:{render(){}},screenManager:{$$uB:{$$rp:game}}}};
  const p={mcf:AnimatedSprite,kxk:AnimatedSprite,gPd:Texture,Kwm:Container,qIA:Sprite,vQo:AnimatedSprite,c75:Texture,U9e:Matrix,g4v:Rectangle,MBZ:Graphics};
  const native={64750:{G:state},90010:p,18052:{TextureCache:{}},97626:{H9:Controller},61251:{We:Body},69781:{qI:Display},99327:{unrelated:true}};
  const raw=id=>native[id]||{};raw.m={99327:()=>{}};
  const queue=[];queue.push=function(row){row[2](raw);};
  const sdk=createSdk(fakeWin({TmuCompatTest:queue}),{autostart:false});sdk.scan();
  assert.equal(raw(99327).unrelated,true);
  assert.equal(sdk.require(99327).xF,Controller);
  assert.equal(sdk.require(4971).kx,Display);
  assert.equal(sdk.pixi().Container,Container);
  assert.equal(sdk.pixi().Sprite,Sprite); // AnimatedSprite and AccessibilityManager are invalid substitutes.
  assert.equal(sdk.pixi().Matrix,Matrix);
  assert.equal(sdk.pixi().Rectangle,Rectangle);
  const session={};state.currentSession=session;assert.equal(state.$$A,session);state.$$A=null;assert.equal(state.currentSession,null);
  assert.equal(state.totalCharacters,11);state.levelIndex=42;assert.equal(state.$$wz,42);
  const c=new (sdk.require(99327).xF)();let calls=0;
  sdk.wrap(c,'beginSessionBind',function(original,args){calls++;return original.apply(this,args);});
  assert.equal(c.$$EM(),'native');assert.equal(calls,1);
  const body=new Body();body.leftPressed=true;assert.equal(body.$$WR,true);assert.deepEqual(body.GetPosition(),{x:2,y:3});assert.ok(sdk.entries(body).some(([key,value])=>key==='leftPressed'&&value===true));assert.equal(Object.getOwnPropertyDescriptor(Body.prototype,'leftPressed').get.__hwNativeName,'$$WR');
  assert.equal(sdk.happyWheels().loadLevelByID(17),17);
  const filter=sdk.compatibleObject({ShouldCollide(){return false;}});assert.equal(filter.$$zlE(),false);
  assert.equal(Object.hasOwn(raw.m,99430),false);
});

// The decoder lives outside the session/physics modules and has static methods.
test('published-level decoder resolves through the compatibility bridge with its native class binding',()=>{
 class Decoder { static $$wY(bytes,key){assert.equal(this,Decoder);return key+':'+bytes[0];} }
 const state={$$cj:'1.99.3',$$A:null},raw=id=>id===64750?{G:state}:id===20760?{No:Decoder}:{};raw.m={};
 const queue=[];queue.push=row=>row[2](raw);const sdk=createSdk(fakeWin({TmuDecoder:queue}),{autostart:false});sdk.scan();
 assert.equal(sdk.require(0xfc39).t7.decryptBytes(new Uint8Array([42]),'author'),'author:42');
 assert.equal(sdk.bridgeRevision,4);
});

test('a bridge revision upgrades an old SDK and remains installed after an independently updated character mod loads',()=>{
 const fs=require('node:fs'),vm=require('node:vm');let stopped=0;
 const sandbox={document:{},console:{log(){}},setInterval(){return 1;},clearInterval(){},HWMod:{version:'1.1.0',stop(){stopped++;}}};sandbox.window=sandbox;
 vm.createContext(sandbox);vm.runInContext(fs.readFileSync('core/hw-mod-sdk.js','utf8'),sandbox);
 const updated=sandbox.HWMod;assert.equal(updated.bridgeRevision,4);assert.equal(stopped,1);
 vm.runInContext(fs.readFileSync('mods/jimbobs-custom-characters/web/game-compat.js','utf8'),sandbox);
 assert.equal(sandbox.HWMod,updated);assert.equal(updated.bridgeRevision,4);
 sandbox.HWMod={version:'9.0.0',stop(){throw Error('Must not downgrade a newer SDK');}};
 vm.runInContext(fs.readFileSync('core/hw-mod-sdk.js','utf8'),sandbox);assert.equal(sandbox.HWMod.version,'9.0.0');
});

test('upgrading a bridge whose webpack chunk already ran reuses its native require handle',()=>{
 const fs=require('node:fs'),vm=require('node:vm');class Decoder{static $$wY(){return '<levelXML/>';}}
 const state={$$cj:'1.99.3',$$A:null},raw=id=>id===64750?{G:state}:id===20760?{No:Decoder}:{};raw.m={};const legacy=function(id){return raw(id);};legacy.native=raw;
 const ignored=[];ignored.push=()=>{throw Error('A second webpack bootstrap is unnecessary');};
 const sandbox={document:{},console:{log(){}},setInterval(){return 1;},clearInterval(){},TmuAlreadyLoaded:ignored,HWMod:{version:'1.1.0',require:legacy,stop(){}}};sandbox.window=sandbox;vm.createContext(sandbox);
 vm.runInContext(fs.readFileSync('core/hw-mod-sdk.js','utf8'),sandbox);
 assert.equal(sandbox.HWMod.bridgeRevision,4);assert.equal(sandbox.HWMod.require(0xfc39).t7.decryptBytes(),'<levelXML/>');
});

test('1.99.4 title menu is reachable from the renderer without the old state module', () => {
  function Renderer() {}
  Renderer.prototype.render = function () {};
  const options = {children: [{text: 'OPTIONS'}]};
  const play = {children: [{text: 'PLAY'}]};
  const menu = {playBtn: play, buttons: [play, options]};
  const app = {renderer: {}, screenManager: {}, $$nB: {$$da: menu}};
  const stage = {children: [{children: [app]}]};
  const Container = function Container() {};
  const pixi = {un9: Renderer, wBy: Container, Kmx: function Texture() {}, n8J: function Marker() {}, eqg: function Sprite() {}, G_D: function Matrix() {}, aJp: function Rectangle() {}, i4b: function Graphics() {}};
  const raw = (id) => id === 83806 ? pixi : {};
  raw.m = {};
  const queue = [];
  queue.push = (row) => row[2](raw);
  const sdk = createSdk(fakeWin({Tmx1994: queue}), {autostart: false});
  sdk.scan();
  pixi.un9.prototype.render(stage);
  const found = sdk.state.rootApp.screenManager.currentScreen.happyWheels.mainMenu;
  assert.equal(found, menu);
  assert.equal(found.optionsBtn, options);
  assert.equal(found.playBtn, play);
  assert.equal(sdk.require(99430).mcf, Container);
});

test('1.99.4 level session is published after the title menu is gone', () => {
  function Renderer() {}
  Renderer.prototype.render = function () {};
  const sprite = {worldTransform: {}};
  const session = {character: {name: 'rider'}, level: {m_physScale: 62.5}, _pixiSprite: sprite};
  function Controller() {}
  Controller.prototype.$$mH = function () { this.restarts = (this.restarts || 0) + 1; };
  Controller.prototype.$$nFr = function () { this.opened = (this.opened || 0) + 1; };
  const controller = new Controller();
  controller.session = session;
  controller.$$QK = {$$Cw: 11152054};
  const app = {renderer: {}, screenManager: {}, $$nB: {$$co: controller}};
  const stage = {children: [{children: [app]}]};
  const pixi = {un9: Renderer};
  const raw = (id) => id === 83806 ? pixi : {};
  raw.m = {};
  const queue = [];
  queue.push = (row) => row[2](raw);
  const sdk = createSdk(fakeWin({Tmx1994: queue}), {autostart: false});
  sdk.scan();
  pixi.un9.prototype.render(stage);
  assert.equal(sdk.state.currentSession, session);
  assert.equal(sdk.state.currentSession.containerSprite.pixiSprite, sprite);
  const found = sdk.state.rootApp.screenManager.currentScreen.happyWheels.sessionController;
  assert.equal(found.session, session);
  found.restartLevel();
  found.openSessionMenu();
  assert.equal(found.restarts, 1);
  assert.equal(found.opened, 1);
  assert.equal(sdk.state.levelIndex, '11152054');
});

test('1.99.4 physics bodies are readable through the names the mods already call', () => {
  function Renderer() {}
  Renderer.prototype.render = function () {};
  function Shape() {}
  function Body() {}
  function World() {}
  const shape = new Shape();
  shape.$$oo = 1; shape.$$vW = 0; shape.$$UF = [{x: 1, y: 2}]; shape.$$iB = {$$H: 8}; shape.$$un = null;
  const body = new Body();
  body.$$un = null; body.$$vw = shape; body.$$nn = {position: {x: 4, y: 5}, R: {col1: {x: 1, y: 0}}}; body.$$w = {x: 0, y: 0}; body.$$GX = 0;
  const world = new World();
  world.$$IR = body;
  body.$$M = world;
  const session = {character: {}, level: {$$Iq: body}, _pixiSprite: {worldTransform: {}}};
  const app = {renderer: {}, screenManager: {}, $$nB: {$$co: {session}}};
  const stage = {children: [{children: [app]}]};
  const pixi = {un9: Renderer};
  const raw = (id) => id === 83806 ? pixi : {};
  raw.m = {};
  const queue = [];
  queue.push = (row) => row[2](raw);
  const sdk = createSdk(fakeWin({Tmx1994: queue}), {autostart: false});
  sdk.scan();
  pixi.un9.prototype.render(stage);
  const found = sdk.state.currentSession.m_world.GetBodyList();
  assert.equal(found.GetPosition().x, 4);
  assert.equal(found.GetAngle(), 0);
  assert.equal(found.GetShapeList().m_type, 1);
  assert.equal(found.GetShapeList().m_vertices[0].y, 2);
  assert.equal(found.m_world, world);
});
