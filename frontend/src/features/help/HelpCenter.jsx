import React, { useEffect, useRef, useState, useMemo } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import CuraiIcon from '../../components/common/CuraiIcon';
import { canOpenPath, homeForUser } from '../../utils/permissions';
import { useGuide } from '../../context/GuideContext';
import { helpTopics } from './helpCatalog';
import { categories, filterTopics, getHelpPath, resolveHelpLocation, resolveReturnPath, pluralRu } from './helpNavigation';
import './HelpCenter.css';

function ScreenshotViewer({ image, onClose }) {
  const dialog = useRef(null);
  useEffect(() => {
    const el = dialog.current;
    if (!el) return undefined;
    const before = document.activeElement;
    el.showModal();
    return () => {
      if (el.open) el.close();
      before?.focus?.();
    };
  }, []);
  return (
    <dialog ref={dialog} className="help-viewer" aria-label={image.caption} onCancel={onClose}
      onClick={event => { if (event.target === dialog.current) onClose(); }}>
      <div className="help-viewer-header">
        <strong>{image.caption}</strong>
        <button type="button" className="help-icon-button" onClick={onClose} aria-label="Закрыть скриншот" autoFocus>
          <CuraiIcon name="close" />
        </button>
      </div>
      <img src={image.src} alt={image.caption} width={image.width} height={image.height} />
    </dialog>
  );
}

function TopicCard({ topic, returnState }) {
  return (
    <Link className="help-topic-card" to={getHelpPath(topic.c, topic.id)} state={returnState}>
      <span className="help-topic-icon"><CuraiIcon name={topic.icon} /></span>
      <span className="help-topic-copy">
        <strong>{topic.title}</strong>
        <span>{topic.desc}</span>
        <small>{topic.images.length} {pluralRu(topic.images.length, "иллюстрация", "иллюстрации", "иллюстраций")}</small>
      </span>
      <CuraiIcon name="arrow-right" className="help-topic-arrow" />
    </Link>
  );
}

function CategoryCard({ category, returnState }) {
  const topicCount = helpTopics.filter(t => t.c === category.id).length;
  return (
    <Link to={getHelpPath(category.id)} state={returnState} className="help-category-card">
      <span className="help-category-icon"><CuraiIcon name={category.icon} /></span>
      <span className="help-category-kicker">{category.name}</span>
      <h2>{category.title}</h2>
      <p>{category.description}</p>
      <div className="help-card-bottom"><span>{topicCount} {pluralRu(topicCount, "раздел", "раздела", "разделов")}</span><span className="help-card-link">Открыть <CuraiIcon name="arrow-right" /></span></div>
    </Link>
  );
}

function SearchField({ value, onChange, id }) {
  return (
    <label className="help-search" htmlFor={id}>
      <CuraiIcon name="search" />
      <input id={id} type="search" value={value} onChange={e => onChange(e.target.value)}
        placeholder={id === "help-home-search" ? "Найти инструкцию, например «запись»" : "Поиск по справке"} aria-label="Поиск по справке" />
      {value && <button type="button" onClick={() => onChange('')} className="help-icon-button" aria-label="Очистить поиск"><CuraiIcon name="close" /></button>}
    </label>
  );
}

export default function HelpCenter({ user }) {
  const location = useLocation();
  const navigate = useNavigate();
  const { openGuideModal } = useGuide();
  const { category, topic, invalid } = resolveHelpLocation(location.pathname, helpTopics);
  const returnTo = resolveReturnPath(location.state?.returnTo, user, canOpenPath, homeForUser);
  const returnState = useMemo(() => ({ returnTo }), [returnTo]);
  const [query, setQuery] = useState('');
  const [image, setImage] = useState(null);
  const categoryTopics = category ? helpTopics.filter(t => t.c === category.id) : [];
  const results = filterTopics(helpTopics, query);
  const relevant = query.trim() ? results : categoryTopics;
  useEffect(() => {
    setQuery('');
    setImage(null);
    window.scrollTo(0, 0);
  }, [location.pathname]);
  const back = () => navigate(returnTo, { replace: true });
  const startGuide = () => { openGuideModal(); navigate(returnTo, { replace: true }); };
  const index = topic ? categoryTopics.findIndex(t => t.id === topic.id) : -1;
  const prev = index > 0 ? categoryTopics[index-1] : null;
  const next = index >= 0 && index < categoryTopics.length-1 ? categoryTopics[index+1] : null;

  return (
    <div className="help-center curai-surface-root">
      <header className="help-topbar">
        <Link to="/help" state={returnState} className="help-brand" aria-label="Curai — центр справки">
          <span className="help-wordmark">curai</span>
          <span className="help-top-divider" />
          <span className="help-top-title"><CuraiIcon name="help" /> Справка</span>
        </Link>
        <div className="help-top-actions">
          <button type="button" className="help-ghost" onClick={startGuide}><CuraiIcon name="play" /> <span>Интерактивный гид</span></button>
          <button type="button" className="help-back" onClick={back}><CuraiIcon name="arrow-left" /><span>Вернуться в CRM</span></button>
        </div>
      </header>

      <main className="help-main" id="help-main">
        {!category && !invalid ? <>
          <section className="help-hero">
            <div className="help-hero-mark"><CuraiIcon name="directory" /></div>
            <div className="help-hero-inner">
              <span className="help-eyebrow">Центр помощи CURAI</span>
              <h1>Как вам помочь?</h1>
              <p>Инструкции по работе с системой: от первой записи пациента до управления сделками.</p>
              <SearchField id="help-home-search" value={query} onChange={setQuery} />
              <div className="help-hero-meta"><span><CuraiIcon name="check" /> Пошаговые инструкции</span><span><CuraiIcon name="file" /> Скриншоты реального интерфейса</span></div>
            </div>
          </section>
          {query.trim() ? <section className="help-section" aria-live="polite">
            <div className="help-section-title"><div><h2>Результаты поиска</h2><p>Найдено: {results.length}</p></div></div>
            {results.length ? <div className="help-topic-grid">{results.map(t => <TopicCard key={t.id} topic={t} returnState={returnState}/>)}</div> : <div className="help-empty"><CuraiIcon name="search"/><h3>Ничего не найдено</h3><p>Попробуйте поиск по другому слову или выберите категорию.</p></div>}
          </section> : <>
            <section className="help-section">
              <div className="help-section-title"><div><h2>Выберите рабочее пространство</h2><p>Начните с нужной категории.</p></div><span className="help-section-count">2 категории · {helpTopics.length} инструкций</span></div>
              <div className="help-category-grid">{categories.map(c => <CategoryCard key={c.id} category={c} returnState={returnState}/>)}</div>
            </section>
            <section className="help-section">
              <div className="help-section-title"><div><h2>С чего начать</h2><p>Часто используемые возможности.</p></div></div>
              <div className="help-topic-grid">{['calendar','patients','consultations','leads'].map(id => helpTopics.find(t => t.id === id)).filter(Boolean).map(t => <TopicCard key={t.id} topic={t} returnState={returnState}/>)}</div>
            </section>
          </>}
        </> : invalid ? <div className="help-empty">
          <CuraiIcon name="help" /><h1>Раздел справки не найден</h1><p>Возможно, ссылка устарела. Выберите одну из доступных категорий.</p><Link to="/help" state={returnState} className="help-primary">На главную справки</Link>
        </div> :
          <div className="help-layout">
            <aside className="help-sidebar" aria-label="Разделы справки">
              <Link to="/help" state={returnState} className="help-side-back"><CuraiIcon name="arrow-left" /> Все категории</Link>
              <SearchField id="help-section-search" value={query} onChange={setQuery} />
              {categories.map(c => (
                <div key={c.id} className="help-side-section">
                  <Link to={getHelpPath(c.id)} state={returnState} className={c.id===category.id ? 'help-side-category active' : 'help-side-category'}><CuraiIcon name={c.icon} />{c.name}<CuraiIcon name="arrow-right" /></Link>
                  {c.id === category.id && !query.trim() && <nav aria-label={c.name}>{helpTopics.filter(t => t.c===c.id).map(t => <Link key={t.id} className={'help-side-item'+(t.id===topic?.id?' active':'')} aria-current={t.id===topic?.id?'page':undefined} to={getHelpPath(c.id,t.id)} state={returnState}>{t.title}</Link>)}</nav>}
                </div>
              ))}
            </aside>
            <section className="help-content">
              <nav className="help-breadcrumb" aria-label="Навигация"><Link to="/help" state={returnState}>Справка</Link><span> / </span><Link to={getHelpPath(category.id)} state={returnState}>{category.name}</Link>{topic && <><span> / </span><span>{topic.title}</span></>}</nav>
              {query.trim() ? <>
                <h1>Результаты поиска</h1><p className="help-subtitle">Найдено: {results.length}</p>
                {results.length ? <div className="help-topic-grid">{results.map(t => <TopicCard key={t.id} topic={t} returnState={returnState}/>)}</div> : <div className="help-empty"><CuraiIcon name="search" /><p>Ничего не найдено. Попробуйте другое слово.</p></div>}
              </> : topic ? <article className="help-article">
                <div className="help-article-heading">
                  <span className="help-topic-icon"><CuraiIcon name={topic.icon} /></span>
                  <div><span className="help-eyebrow">{category.name} · Инструкция</span><h1>{topic.title}</h1></div>
                </div>
                <p className="help-article-intro">{topic.desc}</p>
                <div className="help-step-card">
                  <h2>Как пользоваться</h2>
                  <ol>{topic.steps.map((step,i) => <li key={step}><span className="help-step-number">{i+1}</span><div>{step}</div></li>)}</ol>
                  {topic.note && <div className="help-tip"><CuraiIcon name="help" /><p>{topic.note}</p></div>}
                  {topic.route && canOpenPath(user,topic.route) && <button type="button" className="help-open-section" onClick={() => navigate(topic.route)}><CuraiIcon name="arrow-right" /> Открыть этот раздел в CRM</button>}
                </div>
                <div className="help-section-title help-gallery-heading"><div><h2>Интерфейс</h2><p>Нажмите на изображение для увеличения. Все данные демонстрационные.</p></div><span className="help-section-count">{topic.images.length} {pluralRu(topic.images.length, "иллюстрация", "иллюстрации", "иллюстраций")}</span></div>
                <div className="help-gallery">
                  {topic.images.map((img,i) => <figure key={img.src} className={i===0?'help-screenshot featured':'help-screenshot'}>
                    <button type="button" onClick={() => setImage(img)} aria-label={'Увеличить: '+img.caption}>
                      <img src={img.src} alt={img.caption} width={img.width} height={img.height} loading="lazy" decoding="async" />
                      <span className="help-zoom"><CuraiIcon name="fullscreen" /></span>
                    </button>
                    <figcaption><span className="help-shot-no">{String(i+1).padStart(2,'0')}</span>{img.caption}</figcaption>
                  </figure>)}
                </div>
                <nav className="help-pagination" aria-label="Другие инструкции">
                  {prev ? <Link to={getHelpPath(prev.c,prev.id)} state={returnState}><CuraiIcon name="arrow-left" /><span><small>Предыдущая</small>{prev.title}</span></Link> : <span/>}
                  {next ? <Link to={getHelpPath(next.c,next.id)} state={returnState}><span><small>Следующая</small>{next.title}</span><CuraiIcon name="arrow-right" /></Link> : <span/>}
                </nav>
              </article> : <>
                <div className="help-category-heading"><span className="help-category-icon"><CuraiIcon name={category.icon}/></span><div><span className="help-eyebrow">{category.name} · Справка</span><h1>{category.title}</h1><p className="help-subtitle">{category.description}</p></div></div>
                <div className="help-topic-grid">{relevant.map(t => <TopicCard key={t.id} topic={t} returnState={returnState}/>)}</div>
              </>}
            </section>
          </div>}
      </main>
      <footer className="help-footer"><span>curai · Справочный центр</span><span>Интерфейс от 24.12.2026 · Демонстрационные данные</span></footer>
      {image && <ScreenshotViewer image={image} onClose={() => setImage(null)} />}
    </div>
  );
}
