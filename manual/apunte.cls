\NeedsTeXFormat{LaTeX2e}
\ProvidesClass{apunte}[2026/08/20 Clase para apuntes de catedra]

% Opciones no reconocidas se pasan a book (oneside, twoside, openany, etc.)
\DeclareOption*{\PassOptionsToClass{\CurrentOption}{book}}
\ProcessOptions\relax
\LoadClass[11pt]{book}

% -----------------------------------------------------------------------------
% Idioma, matematica y tipografia
% -----------------------------------------------------------------------------
\RequirePackage[spanish]{babel}
\RequirePackage{amssymb,amsmath,amsthm}
\RequirePackage{fontspec}
\defaultfontfeatures{Ligatures=TeX}
\setmainfont{Roboto Condensed}
\RequirePackage{bm}
\RequirePackage{mathrsfs}
\RequirePackage{bbm}
\RequirePackage{adjustbox}

% -----------------------------------------------------------------------------
% Pagina, referencias, indices y elementos generales
% -----------------------------------------------------------------------------
\RequirePackage[a4paper,driver=xetex,top=2.5cm,bottom=2.7cm,
  layouthoffset=10mm,left=1.5cm,right=6.2cm,marginparwidth=3.5cm]{geometry}
\RequirePackage{fancyhdr}
\RequirePackage{marginnote}
\RequirePackage{imakeidx}
\RequirePackage[spanish]{varioref}
\RequirePackage{hyperref}
\RequirePackage{graphicx}
\RequirePackage{float}
\RequirePackage{array}
\RequirePackage{enumerate}
\RequirePackage[inline]{enumitem}
\RequirePackage{booktabs}
\RequirePackage{longtable}
\RequirePackage{lscape}
\RequirePackage{appendix}
\RequirePackage{chngcntr}
\RequirePackage{calc}
\RequirePackage{url}
\RequirePackage{color}
\RequirePackage{colortbl}
\RequirePackage{wasysym}
\RequirePackage{verbatim}
\RequirePackage{empheq}

% -----------------------------------------------------------------------------
% Cajas, TikZ y entornos
% -----------------------------------------------------------------------------
\RequirePackage{tikz}
\RequirePackage[framemethod=TikZ]{mdframed}
\RequirePackage[breakable,many]{tcolorbox}
\RequirePackage{etoolbox}
\tcbset{nobeforeafter}

% -----------------------------------------------------------------------------
% Encabezados de pagina
% -----------------------------------------------------------------------------
\fancyfoot{}
\fancyhead[RO,LE]{\thepage}
\fancyhead[LO]{\leftmark}
\fancyhead[RE]{\rightmark}
\setlength{\headheight}{14pt}

% -----------------------------------------------------------------------------
% Apéndices
% -----------------------------------------------------------------------------
\AtBeginEnvironment{subappendices}{%
  \chapter*{Apéndices}%
  \addcontentsline{toc}{chapter}{Apéndices}%
  \counterwithin{figure}{section}%
  \counterwithin{table}{section}%
}

% -----------------------------------------------------------------------------
% Comandos matematicos generales
% -----------------------------------------------------------------------------
\newenvironment{demo}{\noindent\emph{Dem.}}{\hfill\qed\newline\vspace{5pt}}
\newcounter{observa}[section]
\renewcommand{\theobserva}{\thesection.\arabic{observa}}

\newenvironment{observa}
  {\refstepcounter{observa}%
   \par\medskip
   \noindent\textbf{Observación \theobserva:}\ }
  {\par\medskip}

\newcommand{\C}{\overline}
\newcommand{\com}{\mathbb{C}}
\newcommand{\rr}{\mathbb{R}}
\newcommand{\nn}{\mathbb{N}}
\newcommand{\xb}{\vec{x}}
\renewcommand{\epsilon}{\varepsilon}
\renewcommand{\lim}{\mathop{\rm lím}}
\renewcommand{\inf}{\mathop{\rm ínf}}
\renewcommand{\liminf}{\mathop{\rm líminf}}
\renewcommand{\limsup}{\mathop{\rm límsup}}
\renewcommand{\min}{\mathop{\rm mín}}
\renewcommand{\max}{\mathop{\rm máx}}
\renewcommand{\b}[1]{\boldsymbol{#1}}

\DeclareRobustCommand{\rchi}{{\mathpalette\irchi\relax}}
\newcommand{\irchi}[2]{\raisebox{\depth}{$#1\chi$}}

\DeclareMathOperator{\atan2}{atan2}
\DeclareMathOperator{\sen}{sen}
\DeclareMathOperator{\sn}{sn}
\DeclareMathOperator{\sign}{sign}
\DeclareMathOperator{\GL}{GL}
\DeclareMathOperator{\SO}{SO}
\DeclareMathOperator{\Or}{O}
\DeclareMathOperator{\anti}{\mathfrak{so}}

% -----------------------------------------------------------------------------
% Estilo visual de teoremas y similares
% -----------------------------------------------------------------------------
\definecolor{mycolor}{RGB}{204,179,174}
\tcbset{highlight math style={enhanced,
  colframe=red!60!black,colback=mycolor,arc=4pt,boxrule=1pt,
  drop fuzzy shadow}}

\pgfdeclareverticalshading{exersicebackground}{100bp}
  {color(0bp)=(black!40);color(50bp)=(black!0)}

\mdfdefinestyle{MiEstilo}{
  innertopmargin=10pt,
  linecolor=white!100,
  linewidth=2pt,
  topline=true,
  tikzsetting={shading=exersicebackground}
}

% Macro auxiliar para los entornos enmarcados.
% Se conserva la numeracion independiente de cada tipo, como en el original.
\makeatletter
\newcommand{\apunte@entorno}[4]{%
  \newcounter{#1}[chapter]%
  \expandafter\renewcommand\csname the#1\endcsname{\arabic{chapter}.\arabic{#1}}%
  \newenvironment{#1}[2][]{%
    \refstepcounter{#1}%
    \mdfsetup{style=MiEstilo}%
    \ifstrempty{##1}%
      {\begin{mdframed}\strut\textbf{#2~\csname the#1\endcsname}\label{##2}}%
      {\begin{mdframed}\strut\textbf{#2~\csname the#1\endcsname~(##1)}\label{##2}}%
  }{\end{mdframed}}%
}

\apunte@entorno{teorema}{Teorema}{}{}
\apunte@entorno{lema}{Lema}{}{}
\apunte@entorno{definicion}{Definición}{}{}
\apunte@entorno{corolario}{Corolario}{}{}
\apunte@entorno{ejercicio}{Ejercicio}{}{}
\apunte@entorno{proposicion}{Proposición}{}{}
\makeatother

\newlength{\mylength}
\setlength{\mylength}{\topsep+\parskip}
\newenvironment{prf}
  {\par\noindent\textbf{Demostración.}}
  {\qed\newline\vspace{\mylength}}

\newcounter{ejemplo}[chapter]
\renewcommand{\theejemplo}{\arabic{chapter}.\arabic{section}.\arabic{ejemplo}}
\newenvironment{ejemplo}[2][]{%
  \medskip\par
  \refstepcounter{ejemplo}%
  \noindent\textbf{Ejemplo~\theejemplo}%
  \ifstrempty{#1}{}{~(#1)}%
  \ifstrempty{#2}{}{\label{#2}}%
}{\medskip\par}

\newcounter{observacion}[chapter]
\renewcommand{\theobservacion}{\arabic{chapter}.\arabic{section}.\arabic{observacion}}
\newenvironment{observacion}{%
  \refstepcounter{observacion}%
  \noindent\textbf{Observación~\theobservacion}
}{}

% -----------------------------------------------------------------------------
% Estilo de capitulos y secciones
% -----------------------------------------------------------------------------
\makeatletter
\newcommand\makeSecHead[4][\fbox]{%
  \@namedef{#2}{\@ifnextchar*{\@nameuse{#2@i}}{\@nameuse{#2@ii}}}%
  \expandafter\def\csname#2@i\endcsname*##1{\par\vspace{#4}\noindent
    #1{\parbox{\dimexpr\textwidth-2\fboxsep-2\fboxrule}{%
      \normalfont\normalsize#3\makebox[40pt][l]{}~##1}}\par\vspace{#4}}%
  \expandafter\def\csname#2@ii\endcsname{\@ifnextchar[{\@nameuse{#2@iii}}{\@nameuse{#2@iv}}}%
  \expandafter\def\csname#2@iii\endcsname[##1]##2{\par\vspace{#4}\noindent
    #1{\parbox{\dimexpr\textwidth-2\fboxsep-2\fboxrule}{%
      \refstepcounter{#2}\normalfont\normalsize#3\makebox[40pt][l]{\@nameuse{the#2}}~##2}}%
    \addcontentsline{toc}{#2}{\@nameuse{the#2}~##1}\par\vspace{#4}}%
  \expandafter\def\csname#2@iv\endcsname##1{\par\vspace{#4}\noindent
    #1{\parbox{\dimexpr\textwidth-2\fboxsep-2\fboxrule}{%
      \refstepcounter{#2}\normalfont\normalsize#3\makebox[40pt][l]{\@nameuse{the#2}}~##1}}%
    \addcontentsline{toc}{#2}{\@nameuse{the#2}~##1}\par\vspace{#4}}%
}
\makeSecHead[\colorbox{gray!30}]{chapter}{\Huge\bfseries}{20pt}
\makeSecHead[\colorbox{gray!30}]{section}{\LARGE\bfseries}{15pt}
\makeSecHead[\colorbox{gray!30}]{subsection}{\Large\bfseries}{12pt}
\makeSecHead[\colorbox{gray!30}]{subsubsection}{\large\bfseries}{10pt}
\makeatother

% -----------------------------------------------------------------------------
% Indices y configuracion al comenzar el documento
% -----------------------------------------------------------------------------
\makeindex[title=Índice de Conceptos]
\makeindex[name=personas,title=Índice de Personas,columns=3]
\makeindex[name=simbolos,title=Índice de Símbolos,columns=3]

\AtBeginDocument{%
  \fontsize{11pt}{13.2pt}\selectfont
  \pagestyle{fancy}%
  \hyphenation{res-pec-ti-va-men-te}%
}

\endinput
